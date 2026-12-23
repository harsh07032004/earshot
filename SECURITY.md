# Threat model

What Earshot protects: customers' conversations, one company's data from another's, and the scores that managers act on.
Method: STRIDE on each point where data crosses a trust boundary. Each fixed item has a test in
[`test_security.py`](backend/tests/test_security.py), `test_isolation.py` or `test_delivery.py`.

| Boundary | Threat | STRIDE | OWASP Top 10 (2021) | What stops it | Status |
|---|---|---|---|---|---|
| Browser → API | Guessing passwords | Spoofing | A07 | 10 failures per account and address in 15 minutes; scrypt; same time for unknown emails | **Found and fixed** |
| Browser → API | Huge passwords to exhaust CPU | Denial of service | A04 | 256-character limit before hashing | **Found and fixed** |
| Browser → API | Forged or unsigned token | Spoofing | A07 | HS256 only, required claims, secret of 32+ characters | Covered |
| Browser → API | Reading another company's calls | Information disclosure | A01 | Tenant comes from the token; PostgreSQL row-level security; 404 for foreign ids | Covered |
| Browser → API | An agent uploading or reading colleagues' calls | Elevation of privilege | A01 | Role checks on the server | Covered, see open item 1 |
| Browser → API | SQL injection | Tampering | A03 | Bound parameters only | Covered |
| Browser → API | Framing, content sniffing, cached responses | Information disclosure | A05 | Security headers | **Found and fixed** |
| Pub/Sub → worker | Fake messages | Spoofing | A07 | Google-signed OIDC token, audience and service account checked | Covered |
| Pub/Sub → worker | Missing setting turns that check off | Elevation of privilege | A05 | Refuses all calls unless configured | **Found and fixed** |
| Pub/Sub → worker | Replayed messages change the statistics | Tampering | A08 | Row lock and status check in one transaction | Covered |
| Transcript → model | Prompt injection by breaking out of the data block | Tampering | LLM01 | Our tags are removed from transcripts | **Found and fixed** |
| Transcript → model | Prompt injection inside the data block | Tampering | LLM01 | Fixed schema and labels; quotes must exist in the transcript; the model has no tools | Reduced, see open item 2 |
| GitHub → cloud | Stolen deploy key | Spoofing | A07 | No key exists: Workload Identity Federation, main branch only | Covered |

## Still open

1. **Agents are matched by name.** Two agents with the same name in one company would see each other's calls. The fix is to
   store the user's id on the conversation.
2. **A customer can still influence the summary, sentiment and score** by what they say to the model. No action is taken
   automatically from them. Do not use the score alone to judge a person.
3. **A removed user keeps access until the token expires**, up to 8 hours.
4. **The login limit is per instance**, so the real limit is up to five times higher when Cloud Run scales out.
5. Transcripts are stored as received. Card numbers or other personal data spoken in a call are not redacted.
