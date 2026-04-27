import asyncio
import logging
import hashlib
from typing import Optional
import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

MAX_JOBS = 10

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "es-ES,es;q=0.9,en;q=0.8",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

PLATFORMS = [
    "computrabajo",    # México
    "computrabajo_co", # Colombia
    "computrabajo_ar", # Argentina
    "computrabajo_pe", # Perú
    "computrabajo_cl", # Chile
    "occ",             # México (React)
    "indeed",          # Colombia – elempleo.com
    "bumeran",         # México (React)
    "getonbrd",        # LATAM tech / remoto
]


def _make_id(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()[:12]


def _extract_description(card) -> Optional[str]:
    for tag in ["p", "div", "span"]:
        el = card.find(tag, class_=lambda c: c and "desc" in str(c).lower())
        if el:
            text = el.get_text(strip=True)
            if len(text) > 20:
                return text[:500]
    return None


# ── Computrabajo (shared logic for MX / CO / AR / PE) ────────────────────────

_CT_DOMAINS = {
    "computrabajo":    ("com.mx", "México"),
    "computrabajo_co": ("com.co", "Colombia"),
    "computrabajo_ar": ("com.ar", "Argentina"),
    "computrabajo_pe": ("com.pe", "Perú"),
    "computrabajo_cl": ("cl",     "Chile"),
}


async def _scrape_computrabajo(query: str, platform_key: str) -> list[dict]:
    tld, default_location = _CT_DOMAINS[platform_key]
    results = []
    slug = query.lower().replace(" ", "-")
    # by=pub_date → most recent first
    url = f"https://www.computrabajo.{tld}/trabajo-de-{slug}?by=pub_date"

    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=15, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        cards = (soup.select("article.box_offer")
                 or soup.select("div.offerList article")
                 or soup.find_all("article", limit=MAX_JOBS))

        for card in cards[:MAX_JOBS]:
            try:
                # Use the specific anchor to avoid hidden "Postulado/Vista" spans
                link_el    = card.select_one("a.js-o-link") or card.find("a", href=True)
                company_el = card.select_one("p.dFlex")
                date_el    = card.select_one("p.fc_aux")

                title   = link_el.get_text(strip=True) if link_el else "Sin título"
                company = company_el.get_text(strip=True) if company_el else "Empresa no especificada"

                # Location: the fs16 paragraph that is NOT the company (dFlex)
                loc_p = card.select_one("p.fs16:not(.dFlex)") or card.select_one("p.fs16:not(.vm_fx)")
                location = loc_p.get_text(strip=True) if loc_p else default_location

                # Salary: parent span of the salary icon
                salary_icon = card.select_one("span.i_salary")
                salary = None
                if salary_icon and salary_icon.parent:
                    raw = salary_icon.parent.get_text(strip=True)
                    if raw:
                        salary = raw

                posted = date_el.get_text(strip=True) if date_el else None
                href   = link_el["href"] if link_el else ""
                # Use www.computrabajo.{tld} — the user-facing domain that passes Cloudflare in real browsers
                job_url = href.split("#")[0]
                job_url = job_url if job_url.startswith("http") else f"https://www.computrabajo.{tld}{job_url}"

                if not title or not href:
                    continue

                results.append({
                    "id": _make_id(job_url), "title": title, "company": company,
                    "description": _extract_description(card), "platform": platform_key,
                    "location": location, "salary": salary, "url": job_url,
                    "posted": posted,
                })
            except Exception as e:
                logger.debug("Computrabajo(%s) card error: %s", tld, e)

    except httpx.HTTPStatusError as e:
        logger.warning("Computrabajo(%s) HTTP %s for %s", tld, e.response.status_code, url)
    except Exception as e:
        logger.warning("Computrabajo(%s) error: %s", tld, e)

    logger.info("Computrabajo(%s): %d resultados para '%s'", tld, len(results), query)
    return results


async def scrape_computrabajo(query: str)    -> list[dict]: return await _scrape_computrabajo(query, "computrabajo")
async def scrape_computrabajo_co(query: str) -> list[dict]: return await _scrape_computrabajo(query, "computrabajo_co")
async def scrape_computrabajo_ar(query: str) -> list[dict]: return await _scrape_computrabajo(query, "computrabajo_ar")
async def scrape_computrabajo_pe(query: str) -> list[dict]: return await _scrape_computrabajo(query, "computrabajo_pe")
async def scrape_computrabajo_cl(query: str) -> list[dict]: return await _scrape_computrabajo(query, "computrabajo_cl")


# ── OCC ───────────────────────────────────────────────────────────────────────

async def scrape_occ(query: str) -> list[dict]:
    results = []
    url = f"https://www.occ.com.mx/empleos/de-{query.lower().replace(' ', '-')}/"

    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=15, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        cards = (soup.select("div[data-testid='job-card']") or soup.select("article.job-card")
                 or soup.select("li.vacante")
                 or soup.find_all("div", class_=lambda c: c and "job" in str(c).lower(), limit=MAX_JOBS))

        for card in cards[:MAX_JOBS]:
            try:
                title_el   = card.find("h2") or card.find("h3") or card.find("a")
                company_el = card.find(attrs={"data-testid": "company-name"}) or card.find("span", class_=lambda c: c and "company" in str(c).lower())
                location_el= card.find(attrs={"data-testid": "job-location"}) or card.find("span", class_=lambda c: c and "location" in str(c).lower())
                salary_el  = card.find(attrs={"data-testid": "salary"})
                link_el    = card.find("a", href=True)

                title   = title_el.get_text(strip=True)   if title_el   else "Sin título"
                company = company_el.get_text(strip=True)  if company_el  else "Empresa no especificada"
                location= location_el.get_text(strip=True) if location_el else "México"
                salary  = salary_el.get_text(strip=True)   if salary_el   else None
                href    = link_el["href"] if link_el else ""
                job_url = href if href.startswith("http") else f"https://www.occ.com.mx{href}"

                if title == "Sin título" and not href:
                    continue

                results.append({"id": _make_id(job_url), "title": title, "company": company,
                    "description": _extract_description(card), "platform": "occ",
                    "location": location, "salary": salary, "url": job_url})
            except Exception as e:
                logger.debug("OCC card error: %s", e)

    except httpx.HTTPStatusError as e:
        logger.warning("OCC HTTP %s for %s", e.response.status_code, url)
    except Exception as e:
        logger.warning("OCC error: %s", e)

    logger.info("OCC: %d resultados para '%s'", len(results), query)
    return results


# ── El Empleo (Colombia) ─────────────────────────────────────────────────────

async def scrape_indeed(query: str) -> list[dict]:
    """Scrapes elempleo.com — major job board for Colombia."""
    results = []
    url = f"https://www.elempleo.com/co/ofertas-empleo/{query.lower().replace(' ', '-')}/"

    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=15, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        cards = (soup.select("div.ee-search-result__item") or soup.select("article.job-offer")
                 or soup.find_all("div", class_=lambda c: c and "result" in str(c).lower(), limit=MAX_JOBS))

        for card in cards[:MAX_JOBS]:
            try:
                title_el   = card.find("h2") or card.find("h3") or card.find("a")
                company_el = card.find("span", class_=lambda c: c and "compan" in str(c).lower()) or card.find("p", class_=lambda c: c and "compan" in str(c).lower())
                location_el= card.find("span", class_=lambda c: c and "location" in str(c).lower() or "ciudad" in str(c).lower())
                salary_el  = card.find("span", class_=lambda c: c and "salar" in str(c).lower())
                link_el    = card.find("a", href=True)

                title   = title_el.get_text(strip=True)   if title_el   else "Sin título"
                company = company_el.get_text(strip=True)  if company_el  else "Empresa no especificada"
                location= location_el.get_text(strip=True) if location_el else "Colombia"
                salary  = salary_el.get_text(strip=True)   if salary_el   else None
                href    = link_el["href"] if link_el else ""
                job_url = href if href.startswith("http") else f"https://www.elempleo.com{href}"

                if title == "Sin título" and not href:
                    continue

                results.append({"id": _make_id(job_url), "title": title, "company": company,
                    "description": _extract_description(card), "platform": "indeed",
                    "location": location, "salary": salary, "url": job_url})
            except Exception as e:
                logger.debug("ElEmpleo card error: %s", e)

    except httpx.HTTPStatusError as e:
        logger.warning("ElEmpleo HTTP %s for %s", e.response.status_code, url)
    except Exception as e:
        logger.warning("ElEmpleo error: %s", e)

    logger.info("ElEmpleo (Colombia): %d resultados para '%s'", len(results), query)
    return results


# ── Trabajando.com (Chile, Colombia, Perú, Argentina) ────────────────────────

async def scrape_bumeran(query: str) -> list[dict]:
    """Scrapes Trabajando.com — covers Chile, Colombia, Perú, Argentina."""
    results = []
    url = f"https://www.trabajando.cl/empleos-de-{query.lower().replace(' ', '-')}"

    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=15, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()

        soup = BeautifulSoup(response.text, "html.parser")
        cards = (soup.select("article.aviso") or soup.select("div.aviso")
                 or soup.find_all("article", limit=MAX_JOBS))

        for card in cards[:MAX_JOBS]:
            try:
                title_el   = card.find("h2") or card.find("h3") or card.find("a")
                company_el = card.find("span", class_=lambda c: c and "empresa" in str(c).lower()) or card.find("p", class_=lambda c: c and "empresa" in str(c).lower())
                location_el= card.find("span", class_=lambda c: c and "ubicacion" in str(c).lower()) or card.find("p", class_=lambda c: c and "ubicacion" in str(c).lower())
                link_el    = card.find("a", href=True)

                title   = title_el.get_text(strip=True)   if title_el   else "Sin título"
                company = company_el.get_text(strip=True)  if company_el  else "Empresa no especificada"
                location= location_el.get_text(strip=True) if location_el else "LATAM"
                href    = link_el["href"] if link_el else ""
                job_url = href if href.startswith("http") else f"https://www.trabajando.com{href}"

                if title == "Sin título" and not href:
                    continue

                results.append({"id": _make_id(job_url), "title": title, "company": company,
                    "description": _extract_description(card), "platform": "bumeran",
                    "location": location, "salary": None, "url": job_url})
            except Exception as e:
                logger.debug("Trabajando card error: %s", e)

    except httpx.HTTPStatusError as e:
        logger.warning("Trabajando HTTP %s for %s", e.response.status_code, url)
    except Exception as e:
        logger.warning("Trabajando error: %s", e)

    logger.info("Trabajando.com: %d resultados para '%s'", len(results), query)
    return results


# ── Getonbrd (API pública — tech jobs LATAM) ─────────────────────────────────

async def scrape_getonbrd(query: str) -> list[dict]:
    """Uses Getonbrd's free public API — no scraping needed."""
    results = []
    url = f"https://www.getonbrd.com/api/v0/search/jobs?query={query.replace(' ', '+')}&per_page={MAX_JOBS}&expand=['company']"

    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=20, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()

        data = response.json()
        jobs = data.get("data", [])

        for job in jobs[:MAX_JOBS]:
            try:
                attrs       = job.get("attributes", {})
                company_rel = job.get("relationships", {}).get("company", {}).get("data", {})
                title   = attrs.get("title", "Sin título")
                company = attrs.get("company_name") or company_rel.get("id", "Empresa no especificada")
                location= attrs.get("remote_zone") or attrs.get("country", "LATAM")
                salary  = None
                min_sal = attrs.get("min_salary")
                max_sal = attrs.get("max_salary")
                if min_sal and max_sal:
                    salary = f"${min_sal:,} - ${max_sal:,} USD"
                elif min_sal:
                    salary = f"Desde ${min_sal:,} USD"
                job_url = f"https://www.getonbrd.com/jobs/{job.get('id', '')}"
                description = attrs.get("description", "")[:400] if attrs.get("description") else None

                results.append({"id": _make_id(job_url), "title": title, "company": company,
                    "description": description, "platform": "getonbrd",
                    "location": location + (" (Remoto)" if attrs.get("remote") else ""),
                    "salary": salary, "url": job_url})
            except Exception as e:
                logger.debug("Getonbrd API item error: %s", e)

    except httpx.HTTPStatusError as e:
        logger.warning("Getonbrd HTTP %s for %s", e.response.status_code, url)
    except Exception as e:
        logger.warning("Getonbrd error: %s", e)

    logger.info("Getonbrd: %d resultados para '%s'", len(results), query)
    return results


# ── Entry point ───────────────────────────────────────────────────────────────

def _build_scrapers():
    from scrapers_browser import (
        scrape_occ as scrape_occ_browser,
        scrape_bumeran as scrape_bumeran_browser,
        scrape_trabajando,
        scrape_getonbrd,
    )
    return {
        "computrabajo":    scrape_computrabajo,
        "computrabajo_co": scrape_computrabajo_co,
        "computrabajo_ar": scrape_computrabajo_ar,
        "computrabajo_pe": scrape_computrabajo_pe,
        "computrabajo_cl": scrape_computrabajo_cl,
        "occ":             scrape_occ_browser,
        "indeed":          scrape_indeed,
        "bumeran":         scrape_bumeran_browser,
        "getonbrd":        scrape_getonbrd,
    }

_SCRAPERS = None


async def search_jobs(query: str, platform: str = "all") -> list[dict]:
    """Search one platform or all of them in parallel."""
    global _SCRAPERS
    if _SCRAPERS is None:
        _SCRAPERS = _build_scrapers()

    if platform in _SCRAPERS:
        return await _SCRAPERS[platform](query)

    # "all" — run all scrapers concurrently, merge and cap
    tasks = [fn(query) for fn in _SCRAPERS.values()]
    results_per_platform = await asyncio.gather(*tasks, return_exceptions=True)
    combined = []
    for res in results_per_platform:
        if isinstance(res, list):
            combined.extend(res)
    return combined[:MAX_JOBS]
