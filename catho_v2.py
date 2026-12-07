"""
Catho — Scraper (v7) — com login
pip install selenium webdriver-manager pandas requests beautifulsoup4
"""

import time, json, re, requests, pandas as pd
from datetime import datetime, timedelta, timezone
from bs4 import BeautifulSoup
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException
from webdriver_manager.chrome import ChromeDriverManager

TZ_BR      = timezone(timedelta(hours=-3))
ONTEM      = (datetime.now(TZ_BR) - timedelta(days=1)).date()
HOJE       = datetime.now(TZ_BR).date()
OUTPUT_CSV = f"catho_vagas_{ONTEM}.csv"
LOGIN_URL  = "https://www.catho.com.br/signin/"
START_URL  = "https://www.catho.com.br/vagas/?lastDays=1&sort=date"
EMAIL      = "jaissorv@gmail.com"
PASSWORD   = "*Jrv263120"
MAX_PAGES  = 500
DELAY      = 0.2

def build_driver():
    opts = Options()
    opts.add_argument("--no-sandbox")
    opts.add_argument("--disable-dev-shm-usage")
    opts.add_argument("--window-size=1440,900")
    opts.add_argument("--disable-blink-features=AutomationControlled")
    opts.add_experimental_option("excludeSwitches", ["enable-automation"])
    opts.add_experimental_option("useAutomationExtension", False)
    opts.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
    svc = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=svc, options=opts)
    driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument",
        {"source": "Object.defineProperty(navigator,'webdriver',{get:()=>undefined})"})
    return driver

def dismiss(driver):
    driver.execute_script("""
        ['aceitar','concordo','ok','prosseguir','aceitar tudo','aceitar cookies','entendi','fechar']
        .forEach(w => Array.from(document.querySelectorAll('button,a[role=button]'))
            .filter(b => (b.innerText||'').trim().toLowerCase().includes(w))
            .forEach(b => b.click()));
        document.body.style.overflow = 'auto';
    """)
    time.sleep(0.5)

def login(driver):
    print("[1/4] Login na Catho...")
    driver.get(LOGIN_URL)
    WebDriverWait(driver, 20).until(
        EC.presence_of_element_located((By.TAG_NAME, "body")))
    time.sleep(3)
    dismiss(driver)
    time.sleep(1)

    # Email — confirmado: name='email'
    email_field = WebDriverWait(driver, 10).until(
        EC.presence_of_element_located((By.CSS_SELECTOR, "input[name='email']"))
    )
    email_field.clear()
    email_field.send_keys(EMAIL)

    # Senha — confirmado: name='password'
    pwd_field = driver.find_element(By.CSS_SELECTOR, "input[name='password']")
    pwd_field.clear()
    pwd_field.send_keys(PASSWORD)

    # Botão — confirmado: button[type='submit']
    btn = driver.find_element(By.CSS_SELECTOR, "button[type='submit']")
    driver.execute_script("arguments[0].click();", btn)

    # Aguarda redirect — sai de /signin/
    try:
        WebDriverWait(driver, 15).until(
            lambda d: "signin" not in d.current_url and "login" not in d.current_url
        )
        print(f"    ✓ Login OK — {driver.current_url}")
    except TimeoutException:
        print(f"    ✗ Login falhou — URL: {driver.current_url}")

def parse_cards(html: str) -> tuple[list[dict], bool]:
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.find_all("article", class_=re.compile(r'\boffer\b'))
    rows  = []
    stop  = False
    seen_ids = set()

    for card in cards:
        txt = card.get_text(" ", strip=True)

        if re.search(r'Publicada\s+[Hh]oje|Atualizada\s+[Hh]oje', txt):
            data_pub = str(HOJE)
        elif re.search(r'Publicada\s+[Oo]ntem|Atualizada\s+[Oo]ntem', txt):
            data_pub = str(ONTEM)
        elif re.search(r'Publicada\s+h[aá]\s+\d+\s+dia|Atualizada\s+h[aá]\s+\d+\s+dia', txt):
            stop = True
            continue
        else:
            data_pub = ""

        a = card.find("a", href=re.compile(r'/vagas/[^/]+/\d+'))
        if not a:
            continue
        href = a.get("href", "")
        if not href.startswith("http"):
            href = "https://www.catho.com.br" + href
        m_id = re.search(r'/(\d+)/?', href)
        job_id = m_id.group(1) if m_id else ""

        if job_id in seen_ids:
            continue
        seen_ids.add(job_id)

        titulo_el = card.find("h2", class_="title_offer") or card.find("h2")
        titulo = titulo_el.get_text(strip=True) if titulo_el else a.get_text(strip=True)

        empresa = "Confidencial"
        for cls in ["company_offer", "company", "employer"]:
            el = card.find(class_=re.compile(cls, re.I))
            if el:
                t = el.get_text(strip=True)
                if t and "Confidencial" not in t:
                    empresa = t
                break

        num_m = re.search(r'(\d+)\s+vaga', txt, re.I)
        num_vagas = num_m.group(1) if num_m else "1"

        local_m = re.search(r'\d+\s+vagas?\s*[-–]\s*([^\n\r]+?)(?:\s+R\$|\s+A partir|\s+Até|\s*$)', txt, re.I)
        local = local_m.group(1).strip() if local_m else "—"

        sal_m = re.search(r'R\$\s*[\d\.\,]+(?:\s*\+\s*\d+\s*benefícios)?|[Aa] partir de R\$\s*[\d\.\,]+|[Aa]té R\$\s*[\d\.\,]+', txt)
        salario = sal_m.group().strip() if sal_m else "A combinar"

        rows.append({
            "job_id":       job_id,
            "titulo":       titulo,
            "empresa":      empresa,
            "local":        local,
            "num_vagas":    num_vagas,
            "salario":      salario,
            "data_pub_txt": data_pub,
            "link":         href,
        })

    return rows, stop

def fetch_detail(job_id: str, session: requests.Session) -> dict:
    empty = {"cidade":"—","uf":"—","regime":"—","horario":"—","salario_det":"—",
             "num_vagas_det":"—","data_publicacao":"—","beneficios":"—",
             "habilidades":"—","descricao":"—","info_adicional":"—",
             "titulo_det":"—","empresa_det":"—"}
    if not job_id:
        return empty
    try:
        url = f"https://oferta.catho.com.br/offer/{job_id}/d/j?ipo=42&iapo=1"
        r = session.get(url, timeout=12)
        if r.status_code != 200 or "json" not in r.headers.get("content-type",""):
            return empty
        d = r.json()

        vagas = d.get("vagas") or []
        cidade = vagas[0].get("cidade","—") if vagas else "—"
        uf     = vagas[0].get("uf","—")     if vagas else "—"

        benef = d.get("benef") or []
        beneficios = ", ".join(
            b.get("nome","") if isinstance(b,dict) else str(b) for b in benef
        ) if isinstance(benef, list) else "—"
        beneficios = beneficios or "A consultar"

        habs = d.get("habilidades") or []
        habilidades = ", ".join(
            f"{h.get('hab','')} ({h.get('nivel','')})" if isinstance(h,dict) else str(h)
            for h in habs
        )

        data_pub = str(d.get("dataAtualizacao") or d.get("empContratou") or "—")[:10]
        salario  = ("A combinar" if d.get("salarioACombinar")
                    else d.get("faixaSalarial") or "A combinar")

        contr = d.get("contratante") or {}
        anunc = d.get("anunciante")  or {}
        if isinstance(contr,dict) and contr.get("nome") and not contr.get("confidencial"):
            empresa = contr["nome"]
        elif isinstance(anunc,dict) and anunc.get("nome") and not anunc.get("confidencial"):
            empresa = anunc["nome"]
        else:
            empresa = "Confidencial"

        return {
            "titulo_det":      d.get("titulo","—"),
            "empresa_det":     empresa,
            "cidade":          cidade,
            "uf":              uf,
            "regime":          d.get("regimeContrato","—"),
            "horario":         d.get("horario","—"),
            "salario_det":     salario,
            "num_vagas_det":   str(d.get("jobQuantity","—")),
            "data_publicacao": data_pub,
            "beneficios":      beneficios,
            "habilidades":     habilidades,
            "descricao":       str(d.get("descricao","—"))[:3000],
            "info_adicional":  str(d.get("infoAdicional") or "—"),
        }
    except:
        return empty

def main():
    print(f"{'='*55}")
    print(f"  Catho — vagas de ontem ({ONTEM})")
    print(f"{'='*55}\n")

    driver = build_driver()
    basic_rows = []

    try:
        login(driver)
        time.sleep(2)

        print("[2/4] Navegando listagem...")
        driver.get(START_URL)
        WebDriverWait(driver, 20).until(
            EC.presence_of_element_located((By.TAG_NAME, "body")))
        time.sleep(4)
        dismiss(driver)
        time.sleep(2)

        for page in range(1, MAX_PAGES + 1):
            print(f"    → Pág {page} | {driver.current_url[:65]}", end="")

            rows, stop = parse_cards(driver.page_source)
            basic_rows.extend(rows)
            print(f" | +{len(rows)} | total: {len(basic_rows)}")

            if stop:
                print("    ✓ Vagas mais antigas. Parando.")
                break
            if page >= MAX_PAGES:
                break

            next_url = re.sub(r'[?&]page=\d+', '', driver.current_url)
            sep = "&" if "?" in next_url else "?"
            next_url += f"{sep}page={page+1}"
            if "lastDays" not in next_url:
                next_url += "&lastDays=1"

            driver.get(next_url)
            time.sleep(2.5)

            if "404" in driver.title:
                print("    ✓ Fim das páginas.")
                break

        cookies = {c["name"]: c["value"] for c in driver.get_cookies()}

    finally:
        driver.quit()

    if not basic_rows:
        print("\n✗ Nenhuma vaga encontrada.")
        return

    seen, unique = set(), []
    for r in basic_rows:
        if r["job_id"] not in seen:
            seen.add(r["job_id"])
            unique.append(r)

    print(f"\n[3/4] Buscando detalhes de {len(unique)} vagas...")
    session = requests.Session()
    session.headers.update({
        "User-Agent":      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0.0.0",
        "Accept":          "application/json, */*",
        "Accept-Language": "pt-BR,pt;q=0.9",
        "Referer":         "https://www.catho.com.br/",
    })
    for k, v in cookies.items():
        session.cookies.set(k, v, domain=".catho.com.br")

    final_rows = []
    for i, basic in enumerate(unique, 1):
        det = fetch_detail(basic["job_id"], session)
        row = {
            "titulo":          det["titulo_det"] if det["titulo_det"] != "—" else basic["titulo"],
            "empresa":         det["empresa_det"] if det["empresa_det"] != "—" else basic["empresa"],
            "cidade":          det["cidade"],
            "uf":              det["uf"],
            "local_card":      basic["local"],
            "regime":          det["regime"],
            "horario":         det["horario"],
            "salario":         det["salario_det"] if det["salario_det"] != "—" else basic["salario"],
            "num_vagas":       det["num_vagas_det"] if det["num_vagas_det"] != "—" else basic["num_vagas"],
            "data_publicacao": det["data_publicacao"] if det["data_publicacao"] != "—" else basic["data_pub_txt"],
            "beneficios":      det["beneficios"],
            "habilidades":     det["habilidades"],
            "descricao":       det["descricao"],
            "info_adicional":  det["info_adicional"],
            "link":            basic["link"],
        }
        final_rows.append(row)

        if i % 25 == 0 or i == len(unique):
            print(f"    [{i}/{len(unique)}] ✓")
        time.sleep(DELAY)

    print(f"\n[4/4] Exportando...")
    print(f"{'='*55}")
    print(f"  TOTAL: {len(final_rows)} vagas únicas")
    print(f"{'='*55}")

    if final_rows:
        cols = ["titulo","empresa","cidade","uf","local_card","regime","horario",
                "salario","num_vagas","data_publicacao","beneficios",
                "habilidades","descricao","info_adicional","link"]
        df = pd.DataFrame(final_rows, columns=cols)
        df.index += 1
        df.to_csv(OUTPUT_CSV, index_label="nº", encoding="utf-8-sig")
        print(f"✓ {OUTPUT_CSV}")
        print(df[["titulo","empresa","cidade","uf","num_vagas","salario","data_publicacao"]].head(10).to_string())
    else:
        print("✗ Nenhuma vaga.")

if __name__ == "__main__":
    main()