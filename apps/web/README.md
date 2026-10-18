# SolfaSite web UI

This is a small, build-free browser client served by the FastAPI application at
`/`. It supports registration/sign-in, project creation/selection, MusicXML/PDF/
image upload, queued conversion status, and a source-linked result/review view.

Run the API and worker using the commands in `docs/OPERATIONS.md`; the worker
must have Audiveris installed to recognize PDF or image uploads. Open the API
origin in a browser. In production, serve this directory from the same origin
as the API or configure `ALLOWED_ORIGINS` for a separate host.

`frontend.md` remains the copy-ready UI/UX generation brief and maps each design
to its screen. The sign-in/create-account screen, API-backed Score Library,
Workbench Rules settings, live Processing Job session panel, and Latest Result /
Review Workspace are implemented as responsive, dependency-free templates.
The library includes real project creation, deletion, pagination, and
empty/loading/error states. Settings store profile and display preferences in
the browser; pipeline and audit information is read-only. The processing panel
displays actual job and upload data and marks OMR recognition as not needed for
MusicXML uploads.
