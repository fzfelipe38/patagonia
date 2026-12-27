"""Robô da Missão Patagônia: busca preços no Google Voos (via SerpApi), gera a página e envia o resumo."""
import csv, html, json, os, smtplib, sys, urllib.parse, urllib.request
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage

HOJE = datetime.now(timezone(timedelta(hours=-3))).date()  # horário de Recife
FIM = date(2027, 9, 20)
# Datas de saída testadas (uma por dia, em rodízio). Cada viagem dura 11 noites.
SAIDAS = [date(2027, 8, 31), date(2027, 8, 20), date(2027, 8, 24), date(2027, 8, 27), date(2027, 9, 3),
          date(2027, 9, 7), date(2027, 9, 10), date(2027, 9, 14), date(2027, 9, 17), date(2027, 9, 20)]
BUE = "AEP,EZE"
HIST, PAGINA = "data/historico.csv", "docs/index.html"
CAMPOS = ["dia", "rota", "ida", "volta", "preco", "link"]


def consultas():
    """8 buscas por dia (até 248 por mês, dentro das 250 grátis)."""
    s = SAIDAS[HOJE.toordinal() % len(SAIDAS)]
    v, um, meio = s + timedelta(11), s + timedelta(1), s + timedelta(5)
    fixas = [("Ida El Calafate, volta Ushuaia", "multi", "REC", "FTE", "USH", s, v),
             ("Recife-El Calafate ida e volta", "iv", "REC", "FTE", None, s, v),
             ("Recife-Ushuaia ida e volta", "iv", "REC", "USH", None, s, v),
             ("Recife-Buenos Aires ida e volta", "iv", "REC", BUE, None, s, v),
             ("El Calafate-Ushuaia só ida", "ida", "FTE", "USH", None, meio, None)]
    extras = [("Recife-Santiago ida e volta", "iv", "REC", "SCL", None, s, v),
              ("Santiago-Punta Arenas ida e volta", "iv", "SCL", "PUQ", None, um, v),
              ("Buenos Aires-El Calafate só ida", "ida", BUE, "FTE", None, um, None),
              ("Buenos Aires-Ushuaia só ida", "ida", BUE, "USH", None, um, None),
              ("Ushuaia-Buenos Aires só ida", "ida", "USH", BUE, None, v, None)]
    i = (HOJE.toordinal() * 3) % len(extras)
    return fixas + [extras[(i + k) % len(extras)] for k in range(3)]


def buscar(chave, tipo, origem, destino, origem_volta, ida, volta):
    p = {"engine": "google_flights", "api_key": chave, "currency": "BRL", "hl": "pt", "gl": "br", "deep_search": "true"}
    if tipo == "multi":
        p["type"] = 3
        p["multi_city_json"] = json.dumps([
            {"departure_id": origem, "arrival_id": destino, "date": ida.isoformat()},
            {"departure_id": origem_volta, "arrival_id": origem, "date": volta.isoformat()}])
    else:
        p.update(departure_id=origem, arrival_id=destino, outbound_date=ida.isoformat(), type=1 if tipo == "iv" else 2)
        if volta:
            p["return_date"] = volta.isoformat()
    with urllib.request.urlopen("https://serpapi.com/search.json?" + urllib.parse.urlencode(p), timeout=120) as r:
        d = json.load(r)
    if d.get("error"):
        raise RuntimeError(d["error"])
    precos = [f["price"] for f in d.get("best_flights", []) + d.get("other_flights", []) if f.get("price")]
    link = d.get("search_metadata", {}).get("google_flights_url", "https://www.google.com/travel/flights")
    return (min(precos), link) if precos else None


def ler():
    if not os.path.exists(HIST):
        return []
    with open(HIST, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def melhores(linhas):
    """Menor preço por rota, usando só a leitura mais recente de cada par de datas."""
    ultima = {(l["rota"], l["ida"], l["volta"]): l for l in linhas}
    m = {}
    for l in ultima.values():
        if l["rota"] not in m or float(l["preco"]) < float(m[l["rota"]]["preco"]):
            m[l["rota"]] = l
    return m


def br(d):
    return date.fromisoformat(d).strftime("%d/%m/%Y") if d else "-"


def reais(v):
    return "R$ " + f"{float(v):,.0f}".replace(",", ".")


def pagina(linhas, falhas):
    corpo = "".join(
        f"<tr><td>{html.escape(r)}</td><td><a href='{html.escape(l['link'])}'>{reais(l['preco'])}</a></td>"
        f"<td>{br(l['ida'])}</td><td>{br(l['volta'])}</td><td>{br(l['dia'])}</td></tr>"
        for r, l in sorted(melhores(linhas).items()))
    aviso = f"<p>Falharam hoje: {html.escape(', '.join(falhas))}</p>" if falhas else ""
    return ("<!doctype html><html lang='pt-BR'><meta charset='utf-8'><meta name='viewport' content='width=device-width'>"
            "<title>Missão Patagônia</title><style>body{font-family:sans-serif;margin:16px}table{border-collapse:collapse}"
            "td,th{border:1px solid #ccc;padding:6px 10px}</style><h1>Missão Patagônia</h1>"
            f"<p>Atualizado em {HOJE:%d/%m/%Y}. Preços por pessoa, sem conferir bagagem.</p>{aviso}"
            "<div style='overflow-x:auto'><table><tr><th>Rota</th><th>Menor preço</th><th>Ida</th><th>Volta</th>"
            f"<th>Visto em</th></tr>{corpo}</table></div>"
            "<p>Histórico completo em data/historico.csv no repositório.</p></html>")


def resumo(novas, antigas, falhas):
    quedas, texto = 0, []
    for n in novas:
        iguais = [a for a in antigas if (a["rota"], a["ida"], a["volta"]) == (n["rota"], n["ida"], n["volta"])]
        nota = ""
        if iguais and n["preco"] <= 0.9 * float(iguais[-1]["preco"]):
            quedas += 1
            nota = f" (caiu; antes {reais(iguais[-1]['preco'])})"
        datas = br(n["ida"]) + (f" a {br(n['volta'])}" if n["volta"] else "")
        texto.append(f"- {n['rota']}, {datas}: {reais(n['preco'])}{nota}\n  {n['link']}")
    if falhas:
        texto.append("Falharam: " + ", ".join(falhas))
    titulo = "Preço caiu" if quedas else "Sem queda relevante"
    return titulo, titulo + "\n\n" + "\n".join(texto)


def enviar(titulo, texto):
    usuario, senha, para = (os.getenv(k) for k in ("GMAIL_USER", "GMAIL_APP_PASSWORD", "EMAIL_PARA"))
    if not (usuario and senha and para):
        return
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = f"Missão Patagônia: {titulo}", usuario, usuario
    m["Bcc"] = para
    m.set_content(texto)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s:
        s.login(usuario, senha)
        s.send_message(m)


def main():
    if HOJE > FIM:
        print("Monitoramento encerrado. Desative o workflow.")
        return
    chave = os.getenv("SERPAPI_KEY") or sys.exit("Falta o secret SERPAPI_KEY")
    antigas, novas, falhas = ler(), [], []
    for rota, *args in consultas():
        ida, volta = args[-2], args[-1]
        try:
            achado = buscar(chave, *args)
            if not achado:
                raise RuntimeError("sem preço")
            novas.append(dict(dia=HOJE.isoformat(), rota=rota, ida=ida.isoformat(),
                              volta=volta.isoformat() if volta else "", preco=achado[0], link=achado[1]))
        except Exception as e:  # uma rota com erro não derruba as outras
            print(f"{rota}: {type(e).__name__}: {str(e).replace(chave, '***')}")
            falhas.append(rota)
    if not novas:
        sys.exit("Nenhuma busca funcionou")  # o GitHub avisa que a execução falhou
    os.makedirs("data", exist_ok=True)
    os.makedirs("docs", exist_ok=True)
    existe = os.path.exists(HIST)
    with open(HIST, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, CAMPOS)
        if not existe:
            w.writeheader()
        w.writerows(novas)
    with open(PAGINA, "w", encoding="utf-8") as f:
        f.write(pagina(ler(), falhas))
    enviar(*resumo(novas, antigas, falhas))


if __name__ == "__main__":
    main()
