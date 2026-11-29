"""REST API paketi. `app` uvicorn ve testler için dışa aktarılır."""

from .app import app, create_app

__all__ = ["app", "create_app"]
