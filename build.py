#!/usr/bin/env python3
"""Gera canais.m3u com canais gratuitos (Portugal, lusófonos e internacionais).

Fontes: listas públicas do projeto iptv-org (GitHub).
Corre todos os dias através do GitHub Actions (.github/workflows/atualizar.yml).
"""
import csv
import io
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

RAW = "https://raw.githubusercontent.com/iptv-org"
UA = "Mozilla/5.0 (Linux; Android 11) TiviMate/5"
TESTAR = "--sem-teste" not in sys.argv
MINIMO = 150  # se sair menos do que isto, as fontes falharam: não substitui a lista

# Canais portugueses fixos, por ordem, e o grupo de cada um.
# Nunca são retirados (muitos só funcionam a partir de Portugal); só o endereço é atualizado.
PORTUGAL = [
    ("RTP 1", "Generalistas"), ("RTP 2", "Generalistas"), ("SIC", "Generalistas"), ("TVI", "Generalistas"),
    ("RTP Noticias", "Informação"), ("SIC Notícias", "Informação"), ("CNN Portugal", "Informação"),
    ("ARTV Canal Parlamento", "Informação"),
    ("TVI Ficção", "Entretenimento"), ("TVI Reality", "Entretenimento"), ("RTP Memória", "Entretenimento"),
    ("RTP Açores", "Regionais"), ("RTP Madeira", "Regionais"), ("Porto Canal", "Regionais"),
    ("RTP África", "Internacionais"), ("RTP Mundo", "Internacionais"),
]

LUSOFONOS = [("pt", "Portugal - Outros"), ("ao", "Angola"), ("mz", "Moçambique"), ("cv", "Cabo Verde"), ("br", "Brasil")]
INTERNACIONAIS = ["es", "us", "uk", "fr", "it", "de"]
CATEGORIAS = {
    "movies": "Filmes", "classic": "Filmes", "series": "Séries", "sports": "Desporto", "outdoor": "Desporto",
    "auto": "Desporto", "documentary": "Documentários", "travel": "Documentários", "science": "Documentários",
    "kids": "Infantil", "animation": "Infantil", "comedy": "Comédia",
}
# Serviços gratuitos com publicidade (FAST) e emissoras públicas: fontes oficiais.
HOSTS_OFICIAIS = ("amagi.tv", "wurl.com", "getpublica.com", "ottera.tv", "bozztv.com", "cloudfront.net",
                  "amazonaws.com", "akamaized.net", "rtve.es", "3catdirectes.cat")
# Canais por assinatura: ficam sempre de fora (as versões "grátis" são retransmissões não autorizadas).
PAGOS = re.compile(
    r"^(AXN|Sport ?TV|SporTV|Star |Disney|Nick|ESPN|Eurosport|Telecine|Combate|Sony Channel|Sony Movies|History|GNT|"
    r"GloboNews|Globoplay|Gloob|Comedy Central|TCM|HBO|Band ?Sports|SIC Mulher|SIC Radical|SIC TV|Premiere|Arte 1|"
    r"Rede Globo|TV Globo|ge Fast|Cartoon|Discovery|Fox|Warner|TNT|Universal TV|Canal Brasil|Megapix|Viva|AMC|Viasat|"
    r"Hollywood|Benfica TV|Sporting TV|Porto Canal\+|Eleven|DAZN|Canal\+)", re.I)
HOSTS_SUSPEITOS = re.compile(r"dyndns|ddns|no-ip|rundle\.tv|:\d{4}/(hls|live)/", re.I)


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def blocos(texto):
    linhas = texto.splitlines()
    i = 0
    while i < len(linhas):
        if linhas[i].startswith("#EXTINF"):
            b = [linhas[i]]
            j = i + 1
            while j < len(linhas) and linhas[j].startswith("#"):
                b.append(linhas[j])
                j += 1
            if j < len(linhas) and linhas[j].strip():
                b.append(linhas[j].strip())
                yield b
            i = j + 1
        else:
            i += 1


def nome(b):
    return b[0].split(",", 1)[1]


def limpo(n):
    return re.sub(r"\s*\(\d+[pi]\)|\s*\[[^\]]*\]", "", n).strip()


def com_grupo(b, grupo, n=None):
    cab = re.sub(r' ?group-title="[^"]*"', "", b[0].split(",", 1)[0])
    return [f'{cab} group-title="{grupo}",{n or limpo(nome(b))}'] + b[1:]


def funciona(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Range": "bytes=0-2047"})
        with urllib.request.urlopen(req, timeout=12) as r:
            return r.status < 400 and len(r.read(2048)) > 0
    except Exception:
        return False


def main():
    listas = {}
    for c in [p for p, _ in LUSOFONOS] + INTERNACIONAIS:
        try:
            listas[c] = list(blocos(get(f"{RAW}/iptv/master/streams/{c}.m3u")))
        except Exception as e:
            print(f"aviso: não consegui ler {c}: {e}")
            listas[c] = []
    cats = {r["id"]: r for r in csv.DictReader(io.StringIO(get(f"{RAW}/database/master/data/channels.csv")))}

    vistos = set()
    saida = []

    # 1) Portugal fixo: escolhe a melhor versão (1.ª da lista iptv-org, que vem ordenada por qualidade)
    for alvo, grupo in PORTUGAL:
        opcoes = [b for b in listas["pt"] if limpo(nome(b)).lower() == alvo.lower() and not HOSTS_SUSPEITOS.search(b[-1])]
        if not opcoes:
            print(f"aviso: {alvo} não encontrado nas fontes")
            continue
        if TESTAR:
            bons = [b for b in opcoes if funciona(b[-1])]
            opcoes = bons or opcoes  # se nenhum responder daqui (bloqueio geográfico), mantém mesmo assim
        saida.append(("p", com_grupo(opcoes[0], "Portugal - " + grupo, alvo)))
        vistos.add(alvo.lower())

    # 2) Restantes candidatos
    candidatos = []
    for c, grupo in LUSOFONOS:
        for b in listas[c]:
            n = limpo(nome(b))
            if PAGOS.search(n) or HOSTS_SUSPEITOS.search(b[-1]):
                continue
            if c == "br" and "Geo-blocked" in b[0]:
                continue
            candidatos.append((grupo, n, b))
    for c in INTERNACIONAIS:
        for b in listas[c]:
            m = re.search(r'tvg-id="([^"@]*)', b[0])
            info = cats.get(m.group(1) if m else "")
            if not info or info["is_nsfw"] == "TRUE" or info["closed"]:
                continue
            grupos = [CATEGORIAS[x] for x in info["categories"].split(";") if x in CATEGORIAS]
            host = urlparse(b[-1]).hostname or ""
            n = limpo(nome(b))
            if not grupos or not host.endswith(HOSTS_OFICIAIS) or "Geo-blocked" in b[0] or PAGOS.search(n):
                continue
            candidatos.append((grupos[0], n, b))

    unicos = []
    for g, n, b in candidatos:
        if n.lower() in vistos:
            continue
        vistos.add(n.lower())
        unicos.append((g, n, b))

    if TESTAR:
        with ThreadPoolExecutor(max_workers=32) as ex:
            ok = list(ex.map(lambda t: funciona(t[2][-1]), unicos))
        falhados = [n for (g, n, b), k in zip(unicos, ok) if not k]
        unicos = [t for t, k in zip(unicos, ok) if k]
        print(f"retirados por não responderem: {len(falhados)}")

    ordem = ["Portugal - Outros", "Angola", "Moçambique", "Cabo Verde", "Brasil",
             "Filmes", "Séries", "Desporto", "Documentários", "Infantil", "Comédia"]
    unicos.sort(key=lambda t: (ordem.index(t[0]) if t[0] in ordem else 99, t[1].lower()))
    for g, n, b in unicos:
        saida.append(("o", com_grupo(b, g, n)))

    total = len(saida)
    print(f"canais na lista: {total}")
    if total < MINIMO:
        print("Poucos canais: as fontes devem ter falhado. A lista anterior fica como está.")
        sys.exit(0)
    linhas = ["#EXTM3U"]
    for _, b in saida:
        linhas += b
    with open("canais.m3u", "w", encoding="utf-8") as f:
        f.write("\n".join(linhas) + "\n")


if __name__ == "__main__":
    main()
