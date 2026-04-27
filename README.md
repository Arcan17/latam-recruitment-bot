# LATAM Recruitment Bot

Herramienta de automatizacion para busqueda de empleo en America Latina. Cubre **9 plataformas en 5 paises** (MX, CO, AR, PE, CL) y genera pitches personalizados con Claude AI para cada vacante.

![Python](https://img.shields.io/badge/Python-3.10+-blue)
![FastAPI](https://img.shields.io/badge/Backend-FastAPI-green)
![Claude](https://img.shields.io/badge/AI-Claude%20API-orange)

## Que hace

- Busca vacantes en tiempo real en 9 plataformas de 5 paises latinoamericanos
- Genera cartas de presentacion personalizadas con Claude AI para cada candidato y vacante
- Pipeline Kanban para gestionar y hacer seguimiento del estado de cada aplicacion
- Interfaz web SPA sin frameworks para gestionar perfiles y aplicaciones

## Plataformas cubiertas

| Pais | Plataformas |
|---|---|
| Mexico | Computrabajo MX, OCC |
| Colombia | Computrabajo CO, El Empleo Colombia |
| Argentina | Computrabajo AR, Bumeran |
| Peru | Computrabajo PE |
| Chile | Computrabajo CL, Getonbrd |

## Quickstart

```bash
# 1. Clonar / entrar al directorio
cd recruitment-bot

# 2. Ambiente virtual
python -m venv venv
source venv/bin/activate   # Mac/Linux
# venv\Scripts\activate    # Windows

# 3. Dependencias
pip install -r requirements.txt

# 4. Variables de entorno
cp .env.example .env
# Edita .env y coloca tu ANTHROPIC_API_KEY

# 5. Ejecutar
python main.py
```

Abre **http://localhost:8000/docs** para la documentación interactiva (Swagger UI).

---

## Endpoints

| Método | Ruta | Descripción |
|--------|------|-------------|
| GET | `/health` | Status del servidor |
| POST | `/api/search-jobs` | Buscar trabajos en Computrabajo / OCC |
| POST | `/api/generate-application` | Generar pitch con Claude AI |
| POST | `/api/create-user` | Registrar candidato |
| GET | `/api/users/{id}` | Perfil del candidato |
| GET | `/api/applications/{id}` | Historial de aplicaciones |

---

## Flujo típico

1. **Crear usuario** → `POST /api/create-user`
2. **Buscar trabajos** → `POST /api/search-jobs` (guarda los jobs en DB)
3. **Generar pitch** → `POST /api/generate-application` con el `user_id` y el `job_id` devuelto por el paso anterior
4. Consultar historial → `GET /api/applications/{user_id}`

---

## Variables de entorno

| Variable | Descripción | Default |
|----------|-------------|---------|
| `ANTHROPIC_API_KEY` | API key de Anthropic | *requerida* |
| `DATABASE_URL` | URL de SQLite | `sqlite:///recruitment_bot.db` |
| `CLAUDE_MODEL` | Modelo de Claude a usar | `claude-opus-4-5` |
| `DEBUG` | Activa hot-reload y logs verbosos | `false` |
| `HOST` | Host del servidor | `0.0.0.0` |
| `PORT` | Puerto | `8000` |

---

## Estructura del proyecto

```
recruitment-bot/
├── main.py          # FastAPI app + entry point
├── models.py        # SQLAlchemy models (User, Job, Application)
├── database.py      # Configuración de SQLite
├── scrapers.py      # Web scraping (Computrabajo + OCC)
├── api.py           # Todos los endpoints
├── requirements.txt
├── .env.example
└── README.md
```

---

## Notas sobre el scraping

Los selectores CSS de Computrabajo y OCC pueden cambiar sin previo aviso.
Si los resultados devuelven 0 jobs, revisa la consola — el bot loguea las URLs consultadas y
cualquier error de parseo. El código usa selectores con fallback para ser resiliente.
