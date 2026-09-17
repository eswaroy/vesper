"""TOOL handlers: deterministic code, run through the sandbox.

Keep module-level imports light. Every sandboxed call starts a fresh process that
imports the handler's module, so heavy libraries (PyMuPDF, pdf2docx, python-docx)
are imported inside the functions that use them.
"""
