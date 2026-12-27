---
applyTo: "**/*.py"
---

# Python conventions

- Use type hints on all public functions.
- Keep functions under 40 lines.
- Raise a subclass of `AppError` instead of returning `None` on failure.
- Log through `structlog`; `print` breaks the JSON log pipeline.
