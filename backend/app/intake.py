"""The Eyes — Phase 3: reading new-client intake forms from photos. 👀

ELI10: when a new client visits, they fill a paper form (name, phone,
allergies, consent). Staff used to re-type these into the computer —
boring and error-prone. Now: snap a photo, upload it, and the AI reads
it into the database.

How the reading works (the 2026 way): we don't run classic OCR at all.
gpt-4o-mini is a VISION model — it looks at the image and both reads
AND understands it in one step ("the scribble next to 'Allergies' says
'PPD hair dye'"). Classic OCR (AWS Textract, Tesseract) still exists
for huge scale, but vision LLMs are how modern pipelines start.

The three safety layers (from our PRD, FR3.1–3.3):
  1. The model reports a CONFIDENCE (0–1) per field — "how sure am I
     that I read this right?"
  2. Validation rules check the extracted facts (phone present? consent
     ticked?).
  3. Anything uncertain or invalid lands in a HUMAN REVIEW QUEUE —
     a person approves/fixes it. AI drafts, humans decide.

⚠️ Privacy: allergy info is "special category" health data (GDPR Art. 9).
That's why the form has an explicit consent checkbox, why no record is
auto-approved without it, and why intake records NEVER go into the RAG
knowledge base.
"""

import base64
import json
import sqlite3
from datetime import datetime
from pathlib import Path

# Reuse rag's OpenAI class — it's already the Langfuse-wrapped one when
# tracing is enabled, so every form-reading call lands in the flight recorder.
from .rag import LANGFUSE_ENABLED, OpenAI
from .booking import DB_FILE

VISION_MODEL = "gpt-4o-mini"
CONFIDENCE_THRESHOLD = 0.80  # any field below this → human review

_client: OpenAI | None = None


def _get_client() -> OpenAI:
    global _client
    if _client is None:
        _client = OpenAI()
    return _client


# ---------- storage ----------

def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    return conn


def ensure_table() -> None:
    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS client_intake (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                file_name TEXT NOT NULL,
                full_name TEXT,
                phone TEXT,
                email TEXT,
                allergies TEXT,
                preferred_stylist TEXT,
                consent_given INTEGER NOT NULL DEFAULT 0,
                extracted_json TEXT NOT NULL,
                overall_confidence REAL NOT NULL,
                status TEXT NOT NULL,          -- 'approved' | 'needs_review' | 'rejected'
                review_reasons TEXT,
                created_at TEXT NOT NULL,
                reviewed_at TEXT
            )
        """)


# ---------- extraction (the actual "eyes") ----------

# Structured Outputs: we hand OpenAI a strict JSON shape and the model is
# FORCED to fill exactly that shape — no "sorry, here's an essay" surprises.
_FIELD = {
    "type": "object",
    "properties": {
        "value": {"type": ["string", "null"], "description": "Exactly what is written, or null if blank/absent"},
        "confidence": {"type": "number", "description": "0-1: how legible/certain the reading is"},
    },
    "required": ["value", "confidence"],
    "additionalProperties": False,
}

EXTRACTION_SCHEMA = {
    "name": "salon_intake_form",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "full_name": _FIELD,
            "phone": _FIELD,
            "email": _FIELD,
            "allergies": _FIELD,
            "preferred_stylist": _FIELD,
            "consent_given": {
                "type": "object",
                "properties": {
                    "value": {"type": "boolean", "description": "Is the consent box ticked/signed?"},
                    "confidence": {"type": "number"},
                },
                "required": ["value", "confidence"],
                "additionalProperties": False,
            },
            "notes": {"type": "string", "description": "Anything unusual about the form or handwriting"},
        },
        "required": ["full_name", "phone", "email", "allergies",
                     "preferred_stylist", "consent_given", "notes"],
        "additionalProperties": False,
    },
}

EXTRACTION_PROMPT = """You are reading a photo/scan of a salon new-client intake form.
Extract EXACTLY what is written — never invent or "improve" values.
For each field give a confidence from 0 to 1 (1 = perfectly legible, 0.5 = a guess).
If a field is blank or missing, use value null with high confidence (you're sure it's blank).

Two hard cases — be extra careful:
- PHONE NUMBERS: transcribe digit by digit, then re-count the digits to verify
  your transcription. If you cannot verify every single digit, set confidence
  below 0.8. Never pad or guess digits.
- CONSENT CHECKBOX: report true ONLY if a mark (X or tick) is clearly visible
  INSIDE the small square box. An empty box means false — even though the
  consent sentence is printed next to it, printed text is not agreement."""


def _to_png_bytes(file_name: str, data: bytes) -> bytes:
    """FR3.1: accept JPG/PNG as-is; render page 1 of a PDF to an image."""
    if file_name.lower().endswith(".pdf"):
        import pypdfium2

        page = pypdfium2.PdfDocument(data)[0]
        return page.render(scale=2.0).to_pil()._repr_png_()
    return data


def extract_fields(file_name: str, data: bytes) -> dict:
    """One vision call: image in → validated JSON out."""
    png = _to_png_bytes(file_name, data)
    b64 = base64.b64encode(png).decode()

    completion = _get_client().chat.completions.create(
        model=VISION_MODEL,
        response_format={"type": "json_schema", "json_schema": EXTRACTION_SCHEMA},
        messages=[
            {"role": "system", "content": EXTRACTION_PROMPT},
            {"role": "user", "content": [
                {"type": "text", "text": "Read this intake form:"},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
            ]},
        ],
        temperature=0,  # reading a document is not a creative task
    )
    extracted = json.loads(completion.choices[0].message.content)

    # Models sometimes emit the STRING "null" instead of JSON null — a
    # non-empty string that would sneak past "is this field missing?" checks.
    # (We keep words like "None" — a client writing None under allergies is
    # real information; the lowercase JSON artifact "null" is not.)
    for key in ("full_name", "phone", "email", "allergies", "preferred_stylist"):
        value = extracted[key]["value"]
        if isinstance(value, str) and value.strip() in ("null", ""):
            extracted[key]["value"] = None
    return extracted


# ---------- validation + review queue (FR3.3) ----------

def _validate(extracted: dict) -> list[str]:
    """Business rules deciding whether a human must look at this record."""
    reasons = []
    if not (extracted["full_name"]["value"] or "").strip():
        reasons.append("missing name")
    if not (extracted["phone"]["value"] or "").strip():
        reasons.append("missing phone number")
    if not extracted["consent_given"]["value"]:
        reasons.append("consent box not ticked — cannot store personal/allergy data without it")
    for key in ("full_name", "phone", "email", "allergies", "preferred_stylist", "consent_given"):
        if extracted[key]["confidence"] < CONFIDENCE_THRESHOLD:
            reasons.append(f"low confidence on {key} ({extracted[key]['confidence']:.2f})")
    return reasons


def process_upload(file_name: str, data: bytes) -> dict:
    """Full pipeline: read → validate → store → route to queue if unsure."""
    ensure_table()
    extracted = extract_fields(file_name, data)
    reasons = _validate(extracted)
    status = "approved" if not reasons else "needs_review"

    confidences = [extracted[k]["confidence"] for k in
                   ("full_name", "phone", "email", "allergies", "preferred_stylist", "consent_given")]
    overall = round(min(confidences), 3)  # a chain is as strong as its weakest link

    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO client_intake (file_name, full_name, phone, email, allergies, "
            "preferred_stylist, consent_given, extracted_json, overall_confidence, status, "
            "review_reasons, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (file_name,
             extracted["full_name"]["value"], extracted["phone"]["value"],
             extracted["email"]["value"], extracted["allergies"]["value"],
             extracted["preferred_stylist"]["value"], int(extracted["consent_given"]["value"]),
             json.dumps(extracted), overall, status,
             json.dumps(reasons), datetime.now().isoformat(timespec="seconds")),
        )
        record_id = cur.lastrowid

    if LANGFUSE_ENABLED:
        from langfuse import get_client
        get_client().flush()

    return {"id": record_id, "status": status, "overall_confidence": overall,
            "reasons": reasons, "extracted": extracted}


def list_records(status: str | None = None) -> list[dict]:
    ensure_table()
    with _connect() as conn:
        query = "SELECT * FROM client_intake"
        params: tuple = ()
        if status:
            query += " WHERE status = ?"
            params = (status,)
        rows = conn.execute(query + " ORDER BY id DESC", params).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["extracted_json"] = json.loads(d["extracted_json"])
        d["review_reasons"] = json.loads(d["review_reasons"] or "[]")
        out.append(d)
    return out


def review(record_id: int, action: str, corrections: dict | None = None) -> dict:
    """A human's verdict on a queued record. FR3.3's final step.

    action: 'approve' (optionally with corrected field values) or 'reject'.
    """
    ensure_table()
    if action not in ("approve", "reject"):
        return {"ok": False, "error": "action must be 'approve' or 'reject'"}
    allowed = {"full_name", "phone", "email", "allergies", "preferred_stylist"}
    sets, params = [], []
    for field, value in (corrections or {}).items():
        if field in allowed:
            sets.append(f"{field} = ?")
            params.append(value)
    sets.append("status = ?")
    params.append("approved" if action == "approve" else "rejected")
    sets.append("reviewed_at = ?")
    params.append(datetime.now().isoformat(timespec="seconds"))
    params.append(record_id)

    with _connect() as conn:
        cur = conn.execute(f"UPDATE client_intake SET {', '.join(sets)} WHERE id = ?", params)
        if cur.rowcount == 0:
            return {"ok": False, "error": f"no intake record #{record_id}"}
    return {"ok": True, "id": record_id, "status": "approved" if action == "approve" else "rejected"}
