"""Generate fake filled-in intake forms for testing the Eyes. 🧪

We never test with real client data (privacy!), so this script draws
three fictional paper forms as PNG images:

  form_clean.png    everything filled, consent ticked  → should auto-approve
  form_allergy.png  has a hair-dye allergy, consented  → approve + allergy captured
  form_bad.png      no phone, consent NOT ticked       → must land in review queue

Run:  venv\\Scripts\\python scripts\\make_sample_forms.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

OUT = Path(__file__).parent.parent / "data" / "sample_forms"

FORMS = {
    "form_clean.png": {
        "Full name": "Ayesha Malik",
        "Phone": "+92 300 1112233",
        "Email": "ayesha.malik@example.com",
        "Known allergies or reactions": "None",
        "Preferred stylist": "Jenny",
        "consent": True,
    },
    "form_allergy.png": {
        "Full name": "Hina Qureshi",
        "Phone": "+92 321 9998877",
        "Email": "hina.q@example.com",
        "Known allergies or reactions": "PPD hair dye - strong reaction in 2024",
        "Preferred stylist": "Amara",
        "consent": True,
    },
    "form_bad.png": {
        "Full name": "Bilal",
        "Phone": "",
        "Email": "",
        "Known allergies or reactions": "nut oils maybe?",
        "Preferred stylist": "",
        "consent": False,
    },
}


def draw_form(path: Path, fields: dict) -> None:
    img = Image.new("RGB", (900, 640), "white")
    d = ImageDraw.Draw(img)
    d.text((280, 30), "GLOW & GRACE BEAUTY SALON", fill="black", font_size=28)
    d.text((330, 70), "New Client Intake Form", fill="black", font_size=20)

    y = 140
    for label, value in fields.items():
        if label == "consent":
            continue
        d.text((60, y), f"{label}:", fill="black", font_size=18)
        d.line((320, y + 24, 840, y + 24), fill="gray", width=1)
        if value:
            d.text((330, y - 2), str(value), fill="darkblue", font_size=19)
        y += 70

    box = "X" if fields["consent"] else " "
    d.rectangle((60, y, 84, y + 24), outline="black", width=2)
    if fields["consent"]:
        d.text((64, y - 2), box, fill="darkblue", font_size=20)
    d.text((100, y), "I consent to the salon storing my personal and allergy "
                     "information for my treatments.", fill="black", font_size=15)

    OUT.mkdir(parents=True, exist_ok=True)
    img.save(path)
    print(f"  drew {path.name}")


if __name__ == "__main__":
    for name, fields in FORMS.items():
        draw_form(OUT / name, fields)
    print(f"Done — {len(FORMS)} sample forms in {OUT}")
