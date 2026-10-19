# SolfaSite web UI

This is a small, build-free browser client served by the FastAPI application at
`/`. It supports registration/sign-in, project creation/selection, MusicXML/PDF/
image upload, queued conversion status, and a source-linked result/review view.

Run the full app, database, queue, object storage, and OMR worker with
`docker compose up --build -d` as described in `docs/OPERATIONS.md`. The image
includes pinned Audiveris 5.11.0 and migrations run before the API starts. Open
`http://localhost:8000/`. For production, provide a long unique secret and use
a hardened deployment configuration.

`frontend.md` remains the copy-ready UI/UX generation brief and maps each design
to its screen. The sign-in/create-account screen, API-backed responsive Score Library,
Workbench Rules settings, live Processing Job session panel, and Latest Result /
Review Workspace are implemented as responsive, dependency-free templates.
The library includes real project creation, deletion, search, conversion-state
filters, sorting, pagination, and empty/loading/error states. Settings store profile and display preferences in
the browser; pipeline and audit information is read-only. The processing panel
displays actual job and upload data and marks OMR recognition as not needed for
MusicXML uploads.
