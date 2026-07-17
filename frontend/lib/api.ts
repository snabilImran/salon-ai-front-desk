// One switch for "where does the backend live?"
// Locally it's your PC; in production Vercel injects NEXT_PUBLIC_API_URL
// (the Render backend URL) at build time.
export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
