# SolfaSite API

See [the API guide](../../docs/API.md). From this directory, run:

```powershell
uv run uvicorn app.main:app --reload --port 8000
```

The local default uses SQLite and local private file storage. Set environment
variables from the repository `.env.example` to connect the Compose services.
