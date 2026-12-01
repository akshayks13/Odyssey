# Deploy and operate Odyssey

## Deployment shape

The Compose configuration runs the standalone Next.js server and one FastAPI instance. It exposes only the frontend on loopback and mounts a persistent SQLite volume into the backend. Run an HTTPS reverse proxy in front of the frontend for public access. Keep the backend internal.

```bash
docker compose config --quiet
docker compose up --build -d
curl -fsS http://127.0.0.1:3000/api/health
```

Provide `GEMINI_API_KEY` through the environment or a deployment secret. Set `ODYSSEY_SECURE_COOKIES=true` when serving through HTTPS. Keep the proxy read timeout long enough for event streams and pass through buffering controls. Check that a live connection receives a heartbeat before using a managed ingress.

Set `ODYSSEY_SITE_URL` to the public HTTPS origin before building. Odyssey uses it for the homepage canonical URL, the sitemap, and the Open Graph and Twitter preview image. Rebuild if the public domain changes.

Use a persistent local disk with SQLite. Copy it with the SQLite backup API or back up the volume during a stopped, consistent snapshot. Restore into a staging instance and verify that a saved trip opens and can be edited. The database stores browser-owned trips and revision history. Files created by the older prototype remain intact, but its anonymous IDs cannot establish ownership in the new application.

## Launch checks

- Run the backend and browser suites in CI. Try one representative live plan with the configured Gemini model and verify the source labels, budget, and schedule.
- Apply ingress rate limits to public planning and sample endpoints. The backend already limits jobs per browser session and caps queued and running jobs. Keep the public geocoding workload within the fallback provider’s limits.
- Use the sample without a key to verify the deployment and sharing routes. Verify that a second browser cannot access the original private trip URL.
- Monitor queue depth, run failure categories, time to publish, and model usage. Keep traces disabled unless your retention and redaction policy covers trip inputs.
- Review dependencies regularly with `npm audit` and `pip-audit`. Document how the deployment owner handles user deletion requests and backups.

## Operating limits

The release targets a single deployment with a moderate request volume. Each trip has one active writer, and a worker lease prevents two workers from publishing the same job. For higher throughput across machines, move jobs and revision storage to a shared database and use a coordinated provider limiter. Browser cookies provide private ownership on one browser. Cross-device accounts are a separate feature.

## Recover a trip from the prototype

Earlier builds saved itineraries without owner information. Generate a private, one-time recovery code for an existing trip on the machine holding the original database.

```bash
cd backend
python -m services.legacy --list
python -m services.legacy --trip ORIGINAL_ID
```

Give the code only to the trip owner. They enter it under **Saved trips → Recover an older trip**. The app creates a private copy and leaves the original record intact. A code expires after one hour. The process accepts legacy binary state for approved Odyssey models. A trip without editable state can still be viewed and exported.
