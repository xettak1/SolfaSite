# SolfaSite web UI

This is a small, build-free browser client served by the FastAPI application at
`/`. It supports registration/sign-in, project creation/selection, MusicXML/PDF/
image upload, queued conversion status, and a source-linked result/review view.

Run the API and worker using the commands in `docs/OPERATIONS.md`; the worker
must have Audiveris installed to recognize PDF or image uploads. Open the API
origin in a browser. In production, serve this directory from the same origin
as the API or configure `ALLOWED_ORIGINS` for a separate host.

`frontend.md` remains the copy-ready UI/UX generation brief and maps each design
to its screen. The sign-in/create-account screen and the Latest Result / Review
Workspace are now implemented as responsive, dependency-free templates; the
other briefed pages remain part of the follow-up frontend work.
