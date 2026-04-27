import os
import logging
from datetime import datetime
from typing import Optional
import anthropic
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session
from sqlalchemy import func

from database import get_db
from models import User, Job, Application
from scrapers import search_jobs

logger = logging.getLogger(__name__)

router = APIRouter()

# ---------------------------------------------------------------------------
# Pydantic schemas
# ---------------------------------------------------------------------------

class UserCreate(BaseModel):
    name: str
    email: EmailStr
    skills: list[str] = []
    experience_years: int = 0
    location: Optional[str] = None
    languages: list[str] = ["Spanish"]


class UserProfile(BaseModel):
    name: str
    skills: list[str] = []
    experience_years: int = 0
    location: Optional[str] = None
    languages: list[str] = ["Spanish"]


class ApplicationRequest(BaseModel):
    user_id: int
    job_id: str
    user_profile: Optional[UserProfile] = None


class SearchRequest(BaseModel):
    query: str
    platform: str = "all"


class StatusUpdate(BaseModel):
    status: str  # pending | sent | viewed | rejected | interview


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_anthropic_client() -> anthropic.Anthropic:
    api_key = os.getenv("ANTHROPIC_API_KEY")
    if not api_key or api_key.startswith("sk-ant-xxx"):
        raise HTTPException(status_code=500, detail="ANTHROPIC_API_KEY no configurada. Edita el archivo .env")
    return anthropic.Anthropic(api_key=api_key)


def _upsert_job(db: Session, job_data: dict) -> Job:
    existing = db.query(Job).filter(Job.url == job_data["url"]).first()
    if existing:
        return existing
    job = Job(
        title=job_data["title"],
        company=job_data["company"],
        description=job_data.get("description"),
        platform=job_data["platform"],
        location=job_data.get("location"),
        salary=job_data.get("salary"),
        url=job_data["url"],
        posted=job_data.get("posted"),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


# ---------------------------------------------------------------------------
# Dashboard & stats
# ---------------------------------------------------------------------------

@router.get("/stats", summary="Métricas del dashboard")
def get_stats(db: Session = Depends(get_db)):
    total_users   = db.query(func.count(User.id)).scalar()
    total_jobs    = db.query(func.count(Job.id)).scalar()
    total_apps    = db.query(func.count(Application.id)).scalar()

    by_status = (
        db.query(Application.status, func.count(Application.id))
        .group_by(Application.status)
        .all()
    )
    status_breakdown = {s: c for s, c in by_status}

    by_platform = (
        db.query(Job.platform, func.count(Job.id))
        .group_by(Job.platform)
        .all()
    )
    platform_breakdown = {p: c for p, c in by_platform}

    recent = (
        db.query(Application)
        .order_by(Application.created_at.desc())
        .limit(5)
        .all()
    )

    return {
        "totals": {
            "candidates": total_users,
            "jobs_scraped": total_jobs,
            "applications": total_apps,
        },
        "applications_by_status": status_breakdown,
        "jobs_by_platform": platform_breakdown,
        "recent_activity": [
            {
                "id": a.id,
                "candidate": a.user.name if a.user else "N/A",
                "job": a.job.title if a.job else "N/A",
                "company": a.job.company if a.job else "N/A",
                "status": a.status,
                "created_at": a.created_at.isoformat(),
            }
            for a in recent
        ],
    }


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

@router.post("/search-jobs", summary="Buscar trabajos en plataformas LATAM")
async def search_jobs_endpoint(body: SearchRequest, db: Session = Depends(get_db)):
    from scrapers import PLATFORMS
    platform = body.platform.lower()
    if platform not in PLATFORMS + ["all"]:
        raise HTTPException(status_code=400, detail=f"platform debe ser uno de: {', '.join(PLATFORMS + ['all'])}")

    jobs = await search_jobs(body.query, platform)

    for job_data in jobs:
        try:
            _upsert_job(db, job_data)
        except Exception as e:
            logger.warning("Could not persist job %s: %s", job_data.get("url"), e)

    return {
        "query": body.query,
        "platform": platform,
        "results": len(jobs),
        "jobs": jobs,
    }


@router.get("/jobs", summary="Listar trabajos guardados")
def list_jobs(platform: Optional[str] = None, limit: int = 50, db: Session = Depends(get_db)):
    q = db.query(Job)
    if platform:
        q = q.filter(Job.platform == platform)
    jobs = q.order_by(Job.scraped_at.desc()).limit(limit).all()
    return {
        "total": len(jobs),
        "jobs": [
            {
                "id": j.id,
                "title": j.title,
                "company": j.company,
                "platform": j.platform,
                "location": j.location,
                "salary": j.salary,
                "url": j.url,
                "posted": j.posted,
                "scraped_at": j.scraped_at.isoformat(),
            }
            for j in jobs
        ],
    }


# ---------------------------------------------------------------------------
# Users / Candidates
# ---------------------------------------------------------------------------

@router.post("/create-user", summary="Registrar nuevo candidato", status_code=201)
def create_user(body: UserCreate, db: Session = Depends(get_db)):
    if db.query(User).filter(User.email == body.email).first():
        raise HTTPException(status_code=400, detail=f"Ya existe un candidato con el email {body.email}")
    user = User(
        name=body.name, email=body.email, skills=body.skills,
        experience_years=body.experience_years, location=body.location,
        languages=body.languages,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return {"id": user.id, "name": user.name, "email": user.email, "created_at": user.created_at.isoformat()}


@router.get("/users", summary="Listar todos los candidatos")
def list_users(db: Session = Depends(get_db)):
    users = db.query(User).order_by(User.created_at.desc()).all()
    return {
        "total": len(users),
        "candidates": [
            {
                "id": u.id, "name": u.name, "email": u.email,
                "skills": u.skills, "experience_years": u.experience_years,
                "location": u.location, "languages": u.languages,
                "applications": len(u.applications),
                "created_at": u.created_at.isoformat(),
            }
            for u in users
        ],
    }


@router.get("/users/{user_id}", summary="Obtener perfil de candidato")
def get_user(user_id: int, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail=f"Usuario {user_id} no encontrado")
    return {
        "id": user.id, "name": user.name, "email": user.email,
        "skills": user.skills, "experience_years": user.experience_years,
        "location": user.location, "languages": user.languages,
        "created_at": user.created_at.isoformat(),
    }


@router.delete("/users/{user_id}", summary="Eliminar candidato", status_code=204)
def delete_user(user_id: int, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail=f"Usuario {user_id} no encontrado")
    db.query(Application).filter(Application.user_id == user_id).delete()
    db.delete(user)
    db.commit()


# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------

@router.post("/generate-application", summary="Generar pitch personalizado con Claude AI")
async def generate_application(body: ApplicationRequest, db: Session = Depends(get_db)):
    user_obj = db.query(User).filter(User.id == body.user_id).first()
    if not user_obj:
        raise HTTPException(status_code=404, detail=f"Usuario {body.user_id} no encontrado")

    profile = body.user_profile or UserProfile(
        name=user_obj.name, skills=user_obj.skills or [],
        experience_years=user_obj.experience_years,
        location=user_obj.location,
        languages=user_obj.languages or ["Spanish"],
    )

    job_obj = db.query(Job).filter(Job.url.contains(body.job_id)).first()
    if not job_obj:
        raise HTTPException(
            status_code=404,
            detail=f"Trabajo '{body.job_id}' no encontrado. Ejecuta /api/search-jobs primero.",
        )

    system_prompt = (
        "Eres un experto en redacción de cartas de presentación para el mercado laboral "
        "latinoamericano. Tu tarea es generar pitches breves, directos y persuasivos en español. "
        "Responde ÚNICAMENTE con el texto del pitch, sin títulos, sin comillas, sin explicaciones adicionales."
    )

    user_prompt = f"""Escribe un pitch de aplicación laboral personalizado para la siguiente vacante.

VACANTE:
- Título: {job_obj.title}
- Empresa: {job_obj.company}
- Ubicación: {job_obj.location or 'No especificada'}
- Descripción: {(job_obj.description or 'No disponible')[:400]}

PERFIL DEL CANDIDATO:
- Nombre: {profile.name}
- Habilidades: {', '.join(profile.skills) or 'No especificadas'}
- Años de experiencia: {profile.experience_years}
- Ubicación: {profile.location or 'No especificada'}
- Idiomas: {', '.join(profile.languages) or 'Español'}

INSTRUCCIONES:
- Máximo 150 palabras
- Escrito en primera persona
- Incluye: interés genuino en la empresa, skills más relevantes para el puesto, y un CTA claro
- Tono profesional pero cercano
- Sin frases genéricas como "Me dirijo a usted"
"""

    client = _get_anthropic_client()
    try:
        message = client.messages.create(
            model=os.getenv("CLAUDE_MODEL", "claude-opus-4-5"),
            max_tokens=300,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
        )
        pitch = message.content[0].text.strip()
    except anthropic.APIError as e:
        logger.error("Claude API error: %s", e)
        raise HTTPException(status_code=502, detail=f"Error al llamar a Claude API: {e}")

    application = Application(user_id=body.user_id, job_id=job_obj.id, pitch=pitch, status="pending")
    db.add(application)
    db.commit()
    db.refresh(application)

    return {
        "application_id": application.id,
        "job_title": job_obj.title,
        "company": job_obj.company,
        "pitch": pitch,
        "generated_at": application.created_at.isoformat(),
    }


@router.get("/applications/{user_id}", summary="Historial de aplicaciones de un candidato")
def get_applications(user_id: int, db: Session = Depends(get_db)):
    if not db.query(User).filter(User.id == user_id).first():
        raise HTTPException(status_code=404, detail=f"Usuario {user_id} no encontrado")
    apps = db.query(Application).filter(Application.user_id == user_id).order_by(Application.created_at.desc()).all()
    return {
        "user_id": user_id,
        "total": len(apps),
        "applications": [
            {
                "id": a.id,
                "job_title": a.job.title if a.job else "N/A",
                "company": a.job.company if a.job else "N/A",
                "platform": a.job.platform if a.job else "N/A",
                "pitch": a.pitch,
                "status": a.status,
                "created_at": a.created_at.isoformat(),
            }
            for a in apps
        ],
    }


@router.get("/applications", summary="Todas las aplicaciones")
def get_all_applications(status: Optional[str] = None, db: Session = Depends(get_db)):
    q = db.query(Application)
    if status:
        q = q.filter(Application.status == status)
    apps = q.order_by(Application.created_at.desc()).all()
    return {
        "total": len(apps),
        "applications": [
            {
                "id": a.id,
                "candidate": a.user.name if a.user else "N/A",
                "candidate_id": a.user_id,
                "job_title": a.job.title if a.job else "N/A",
                "company": a.job.company if a.job else "N/A",
                "platform": a.job.platform if a.job else "N/A",
                "pitch": a.pitch,
                "status": a.status,
                "created_at": a.created_at.isoformat(),
            }
            for a in apps
        ],
    }


@router.patch("/applications/{application_id}/status", summary="Actualizar estado de aplicación")
def update_application_status(application_id: int, body: StatusUpdate, db: Session = Depends(get_db)):
    valid = {"pending", "sent", "viewed", "interview", "rejected"}
    if body.status not in valid:
        raise HTTPException(status_code=400, detail=f"Status debe ser uno de: {', '.join(valid)}")
    app = db.query(Application).filter(Application.id == application_id).first()
    if not app:
        raise HTTPException(status_code=404, detail=f"Aplicación {application_id} no encontrada")
    app.status = body.status
    db.commit()
    return {"id": application_id, "status": body.status}
