"""
Browser-based scrapers using Playwright.
Handles JS-heavy sites that return empty HTML to plain HTTP requests.
"""
import logging
import hashlib
from typing import Optional
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)
MAX_JOBS = 10


def _make_id(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()[:12]


async def _get_html(url: str, wait_selector: Optional[str] = None, timeout: int = 25000) -> Optional[str]:
    """Launch headless Chromium, render the page, return HTML."""
    try:
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            ctx = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
                locale="es-MX",
                viewport={"width": 1280, "height": 800},
            )
            page = await ctx.new_page()
            await page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            if wait_selector:
                try:
                    await page.wait_for_selector(wait_selector, timeout=8000)
                except Exception:
                    await page.wait_for_timeout(2000)
            else:
                await page.wait_for_timeout(3000)
            html = await page.content()
            await browser.close()
            return html
    except Exception as e:
        logger.warning("Browser error for %s: %s", url, e)
        return None


async def _intercept_json(url: str, api_pattern: str, timeout: int = 25000) -> Optional[dict]:
    """Navigate to url and capture the first XHR/fetch response matching api_pattern."""
    try:
        from playwright.async_api import async_playwright
        captured = {}

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            ctx = await browser.new_context(
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
                locale="es-MX",
            )
            page = await ctx.new_page()

            async def handle_response(response):
                if api_pattern in response.url and not captured.get("data"):
                    try:
                        captured["data"] = await response.json()
                    except Exception:
                        pass

            page.on("response", handle_response)
            await page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            await page.wait_for_timeout(5000)
            await browser.close()

        return captured.get("data")
    except Exception as e:
        logger.warning("Intercept error for %s: %s", url, e)
        return None


# ── OCC México ────────────────────────────────────────────────────────────────

async def scrape_occ(query: str) -> list[dict]:
    """OCC renders jobs with React — needs a real browser."""
    results = []
    url = f"https://www.occ.com.mx/empleos/de-{query.lower().replace(' ', '-')}/"
    logger.info("OCC (browser): fetching %s", url)

    html = await _get_html(url, wait_selector="[class*='JobCard'], article, [class*='job']")
    if not html:
        return results

    soup = BeautifulSoup(html, "html.parser")
    cards = (
        soup.select("[class*='JobCard']") or
        soup.select("article[class*='job']") or
        soup.find_all("article", limit=MAX_JOBS)
    )

    for card in cards[:MAX_JOBS]:
        try:
            title_el    = card.find(["h2", "h3"]) or card.find("a")
            company_el  = card.find(class_=lambda c: c and "company" in c.lower() if c else False)
            location_el = card.find(class_=lambda c: c and "location" in c.lower() if c else False)
            salary_el   = card.find(class_=lambda c: c and "salary" in c.lower() if c else False)
            link_el     = card.find("a", href=True)

            title   = title_el.get_text(strip=True)   if title_el   else "Sin título"
            company = company_el.get_text(strip=True)  if company_el  else "Empresa no especificada"
            location= location_el.get_text(strip=True) if location_el else "México"
            salary  = salary_el.get_text(strip=True)   if salary_el   else None
            href    = link_el["href"] if link_el else ""
            job_url = href if href.startswith("http") else f"https://www.occ.com.mx{href}"

            if not href or title == "Sin título":
                continue

            results.append({"id": _make_id(job_url), "title": title, "company": company,
                "description": None, "platform": "occ",
                "location": location, "salary": salary, "url": job_url})
        except Exception as e:
            logger.debug("OCC card error: %s", e)

    logger.info("OCC: %d resultados para '%s'", len(results), query)
    return results


# ── Bumeran — intercepta la API interna ───────────────────────────────────────

async def _intercept_any_json(url: str, timeout: int = 30000) -> list[dict]:
    """Capture ALL XHR/fetch JSON responses while loading url, return list of (pattern, data) tuples."""
    try:
        from playwright.async_api import async_playwright
        captured = []

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            ctx = await browser.new_context(
                user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
                locale="es-MX",
            )
            page = await ctx.new_page()

            async def handle_response(response):
                ct = response.headers.get("content-type", "")
                if "json" in ct and len(captured) < 20:
                    try:
                        data = await response.json()
                        captured.append((response.url, data))
                    except Exception:
                        pass

            page.on("response", handle_response)
            await page.goto(url, wait_until="domcontentloaded", timeout=timeout)
            await page.wait_for_timeout(6000)
            await browser.close()

        return captured
    except Exception as e:
        logger.warning("intercept_any error for %s: %s", url, e)
        return []


async def scrape_bumeran(query: str) -> list[dict]:
    """Bumeran México — intercepts internal search API."""
    results = []
    url = f"https://www.bumeran.com.mx/empleos-busqueda-{query.lower().replace(' ', '-')}.html"
    logger.info("Bumeran (intercept): %s", url)

    responses = await _intercept_any_json(url)

    for resp_url, data in responses:
        logger.debug("Bumeran XHR: %s keys=%s", resp_url[:80], list(data.keys()) if isinstance(data, dict) else type(data))
        items = []
        if isinstance(data, dict):
            items = (data.get("avisos") or data.get("postings") or data.get("results")
                     or data.get("data") or data.get("jobs") or [])
            if isinstance(items, dict):
                items = items.get("avisos") or items.get("results") or list(items.values())
        elif isinstance(data, list):
            items = data

        if not items:
            continue

        for item in (items if isinstance(items, list) else [])[:MAX_JOBS]:
            try:
                if not isinstance(item, dict):
                    continue
                title   = (item.get("titulo") or item.get("title") or item.get("name") or "Sin título")
                empresa = item.get("empresa") or item.get("company") or {}
                company = (empresa.get("nombre") if isinstance(empresa, dict) else str(empresa)) or "Empresa no especificada"
                location= (item.get("lugarDeTrabajo") or item.get("zona") or item.get("location") or "México")
                job_id  = item.get("id") or item.get("avisoId") or item.get("postingId") or ""
                job_url = f"https://www.bumeran.com.mx/empleos/aviso-{job_id}.html" if job_id else url
                results.append({"id": _make_id(job_url), "title": title, "company": company,
                    "description": None, "platform": "bumeran",
                    "location": location, "salary": None, "url": job_url})
            except Exception as e:
                logger.debug("Bumeran item error: %s", e)

        if results:
            break

    # Fallback: HTML scraping
    if not results:
        logger.info("Bumeran: trying HTML fallback")
        html = await _get_html(url, wait_selector="[class*='JobCard'],[class*='job-card'],article", timeout=25000)
        if html:
            soup = BeautifulSoup(html, "html.parser")
            selectors = ["[class*='JobCard']", "[class*='job-card']", "[class*='aviso']", "article"]
            cards = []
            for sel in selectors:
                cards = soup.select(sel)
                if cards:
                    break
            for card in cards[:MAX_JOBS]:
                try:
                    title_el = card.find(["h2", "h3"]) or card.find("a")
                    link_el  = card.find("a", href=True)
                    title    = title_el.get_text(strip=True) if title_el else "Sin título"
                    href     = link_el["href"] if link_el else ""
                    job_url  = href if href.startswith("http") else f"https://www.bumeran.com.mx{href}"
                    if not href or title == "Sin título":
                        continue
                    results.append({"id": _make_id(job_url), "title": title, "company": "Empresa no especificada",
                        "description": None, "platform": "bumeran", "location": "México", "salary": None, "url": job_url})
                except Exception:
                    continue

    logger.info("Bumeran: %d resultados para '%s'", len(results), query)
    return results


# ── Trabajando.cl (Chile) ─────────────────────────────────────────────────────

async def scrape_trabajando(query: str) -> list[dict]:
    """Trabajando.cl — intercepts internal search API, falls back to HTML."""
    results = []
    url = f"https://www.trabajando.cl/ofertas-de-empleo/?q={query.replace(' ', '+')}"
    logger.info("Trabajando.cl (intercept): %s", url)

    responses = await _intercept_any_json(url)

    for resp_url, data in responses:
        logger.debug("Trabajando XHR: %s keys=%s", resp_url[:80], list(data.keys()) if isinstance(data, dict) else type(data))
        items = []
        if isinstance(data, dict):
            items = (data.get("ofertas") or data.get("results") or data.get("data")
                     or data.get("jobs") or data.get("avisos") or [])
            if isinstance(items, dict):
                items = list(items.values())
        elif isinstance(data, list):
            items = data

        if not items:
            continue

        for item in (items if isinstance(items, list) else [])[:MAX_JOBS]:
            try:
                if not isinstance(item, dict):
                    continue
                title   = item.get("titulo") or item.get("title") or item.get("name") or "Sin título"
                company = item.get("empresa") or item.get("company") or "Empresa no especificada"
                location= item.get("ciudad") or item.get("location") or item.get("region") or "Chile"
                slug    = item.get("slug") or item.get("id") or item.get("offerId") or ""
                job_url = f"https://www.trabajando.cl/oferta/{slug}" if slug else url
                results.append({"id": _make_id(job_url), "title": title, "company": company,
                    "description": None, "platform": "trabajando",
                    "location": location, "salary": None, "url": job_url})
            except Exception as e:
                logger.debug("Trabajando item error: %s", e)

        if results:
            break

    # Fallback: HTML scraping
    if not results:
        logger.info("Trabajando.cl: trying HTML fallback")
        html = await _get_html(url, wait_selector=".result5,.result6,[class*='offer'],[class*='job'],article", timeout=25000)
        if html:
            soup = BeautifulSoup(html, "html.parser")
            cards = []
            for sel in ["[class*='offer-card']", "[class*='job-card']", "[class*='vacante']"]:
                cards = soup.select(sel)
                if cards:
                    break
            if not cards:
                for cls in ["result5", "result6", "result7", "result8", "result9", "result10"]:
                    cards.extend(soup.find_all(class_=cls))
            if not cards:
                cards = soup.find_all("article", limit=MAX_JOBS)
            for card in cards[:MAX_JOBS]:
                try:
                    title_el = card.find(["h2", "h3"]) or card.find("a")
                    link_el  = card.find("a", href=True)
                    title    = title_el.get_text(strip=True) if title_el else "Sin título"
                    href     = link_el["href"] if link_el else ""
                    job_url  = href if href.startswith("http") else f"https://www.trabajando.cl{href}"
                    if not href or not title or title == "Sin título":
                        continue
                    results.append({"id": _make_id(job_url), "title": title, "company": "Empresa no especificada",
                        "description": None, "platform": "trabajando", "location": "Chile", "salary": None, "url": job_url})
                except Exception:
                    continue

    logger.info("Trabajando.cl: %d resultados para '%s'", len(results), query)
    return results


# ── Getonbrd (tech jobs LATAM) — HTML scraping ────────────────────────────────

async def scrape_getonbrd(query: str) -> list[dict]:
    """Getonbrd via browser — good source for tech/remote jobs in LATAM."""
    results = []
    url = f"https://www.getonbrd.com/jobs?q={query.replace(' ', '+')}"
    logger.info("Getonbrd (browser): %s", url)

    html = await _get_html(url, wait_selector="a[class*='gb-results'], li[class*='job']", timeout=20000)
    if not html:
        return results

    soup = BeautifulSoup(html, "html.parser")
    cards = (
        soup.select("a.gb-results-list__item") or
        soup.select("li[class*='job']") or
        soup.select("[class*='JobCard']")
    )

    for card in cards[:MAX_JOBS]:
        try:
            title_el    = card.select_one("h2, h3, [class*='title']")
            company_el  = card.select_one("[class*='company']")
            location_el = card.select_one("[class*='location']")
            href = card.get("href") or (card.find("a", href=True) or {}).get("href", "")

            title   = title_el.get_text(strip=True)   if title_el   else "Sin título"
            company = company_el.get_text(strip=True)  if company_el  else "Empresa no especificada"
            location= location_el.get_text(strip=True) if location_el else "LATAM (Remoto)"
            job_url = href if href.startswith("http") else f"https://www.getonbrd.com{href}"

            if not href or title == "Sin título":
                continue

            results.append({"id": _make_id(job_url), "title": title, "company": company,
                "description": None, "platform": "getonbrd",
                "location": location, "salary": None, "url": job_url})
        except Exception as e:
            logger.debug("Getonbrd card error: %s", e)

    logger.info("Getonbrd: %d resultados para '%s'", len(results), query)
    return results
