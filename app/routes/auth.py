from __future__ import annotations

from datetime import datetime, UTC

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.config import get_settings
from app.security import ADMIN_COOKIE_MAX_AGE, ADMIN_COOKIE_NAME, sign_admin_cookie

router = APIRouter(tags=["auth"])
templates = Jinja2Templates(directory="app/templates")


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request=request, name="login.html", context={"error": None})


@router.post("/login")
def login(password: str = Form(default="")):
    settings = get_settings()
    if not password or password != settings.admin_password:
        raise HTTPException(status_code=401, detail="invalid password")
    token = sign_admin_cookie(settings.session_secret, datetime.now(UTC))
    response = RedirectResponse("/admin", status_code=302)
    response.set_cookie(
        ADMIN_COOKIE_NAME,
        token,
        max_age=ADMIN_COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
    )
    return response


@router.post("/logout")
def logout():
    response = RedirectResponse("/login", status_code=302)
    response.delete_cookie(ADMIN_COOKIE_NAME)
    return response
