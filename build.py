#!/usr/bin/env python3
"""Gera canais.m3u com canais gratuitos (Portugal, lusófonos e internacionais).

Fontes: listas públicas do projeto iptv-org (GitHub).
Corre todos os dias através do GitHub Actions (.github/workflows/atualizar.yml).
"""
import csv
import io
import re
import sys
import unicodedata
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

# Endereços corrigidos à mão, experimentados antes dos das fontes.
CORRECOES = {
    # a versão HD (rtpClean2HD) passou a ter DRM; a versão normal não tem
    "RTP 2": ["https://streaming-live.rtp.pt/liverepeater/rtp2.smil/playlist.m3u8"],
    # sic.m3u8 ficou parado (uma gravação antiga em ciclo); o direto está em sic1080p/sic540p
    "SIC": ["https://sic.live.impresa.pt/sic1080p.m3u8", "https://sic.live.impresa.pt/sic540p.m3u8"],
}

# Entradas de reserva para canais portugueses que desapareçam das fontes públicas
_UA_FF = "#EXTVLCOPT:http-user-agent=Mozilla/5.0 (X11; Linux x86_64; rv:149.0) Gecko/20100101 Firefox/149.0"
RESERVA = {
    "SIC": ['#EXTINF:-1 tvg-id="SIC.pt@SD",SIC', "#EXTVLCOPT:http-referrer=https://sic.pt/", _UA_FF,
            "https://sic.live.impresa.pt/sic1080p.m3u8"],
    "SIC Notícias": ['#EXTINF:-1 tvg-id="SICNoticias.pt@SD",SIC Notícias', "#EXTVLCOPT:http-referrer=https://sicnoticias.pt/",
                     _UA_FF, "https://sicnot.live.impresa.pt/sicnot.m3u8"],
    "RTP 2": ['#EXTINF:-1 tvg-id="RTP2.pt@SD",RTP 2',
              "#EXTVLCOPT:http-user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:93.0) Gecko/20100101 Firefox/93.0",
              "https://streaming-live.rtp.pt/liverepeater/rtp2.smil/playlist.m3u8"],
}

# Guia de programação (EPG): fontes públicas em formato XMLTV.
EPG_FONTES = [
    "https://epgshare01.online/epgshare01/epg_ripper_PT1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_BR1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_BR2.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_PLEX1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_RAKUTEN1.xml.gz",
    "https://epgshare01.online/epgshare01/epg_ripper_DISTROTV1.xml.gz",
    "https://www.open-epg.com/files/portugal1.xml.gz",
]
# Nomes diferentes para o mesmo canal no guia
EPG_ALIASES = {"RTP Mundo": "RTP Internacional", "RTP Noticias": "RTP Notícias"}
EPG_URL = "https://vedderpt.github.io/canais-tv/epg.xml.gz"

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
RELIGIOSOS = re.compile(
    r"man[aá]\b|kuriakos|can[cç][aã]o nova|igreja|church|gospel|evangel|aparecida|pai eterno|rede vida|novo tempo|"
    r"nuevo tiempo|boas novas|universal|impd|rit tv|gide[oõ]es|terceiro anjo|padre|santa cec[ií]lia|plenitude|"
    r"despertar|fonte tv|maanaim|s[eé]culo 21|rede fam[ií]lia|alian[cç]a|bem mais|famatv|npc r[aá]dio|ad?b tv|"
    r"logos|cristo|jesus|b[ií]blia|f[eé] |catolic|cat[oó]lic|adventist|batista", re.I)

# Rádios portuguesas: endereços oficiais (testados). O radio-browser.info só dá os logótipos.
RADIOS = [
    ("Antena 1", "https://streaming-live.rtp.pt/liveradio/antena180a/playlist.m3u8"),
    ("Antena 2", "https://streaming-live.rtp.pt/liveradio/antena280a/playlist.m3u8"),
    ("Antena 3", "https://streaming-live.rtp.pt/liveradio/antena380a/playlist.m3u8"),
    ("RDP África", "https://streaming-live.rtp.pt/liveradio/rdpafrica80a/playlist.m3u8"),
    ("Rádio Comercial", "https://stream-icy.bauermedia.pt/comercial.aac"),
    ("RFM", "https://playerservices.streamtheworld.com/api/livestream-redirect/RFMAAC.aac"),
    ("Renascença", "https://playerservices.streamtheworld.com/api/livestream-redirect/RADIO_RENASCENCAAAC_SC"),
    ("M80", "https://stream-icy.bauermedia.pt/m80nacional.aac"),
    ("Cidade FM", "https://stream-icy.bauermedia.pt/cidade.mp3"),
    ("Smooth FM", "https://stream-icy.bauermedia.pt/smooth.aac"),
    ("Mega Hits", "https://playerservices.streamtheworld.com/api/livestream-redirect/MEGA_HITSAAC.aac"),
    ("TSF", "https://tsfdirecto.tsf.pt/tsfdirecto.mp3"),
    ("Observador", "https://playerservices.streamtheworld.com/api/livestream-redirect/OBSERVADORAAC.aac"),
    ("Rádio Amália", "https://audio.serv.pt/8020/stream.mp3"),
]

# Numeração (canal do comando) por grupo
NUMERACAO = {"Portugal": 1, "Portugal - Outros": 30, "Rádios": 60, "Angola": 100, "Moçambique": 110,
             "Cabo Verde": 120, "Brasil": 200, "Filmes": 500, "Séries": 560, "Desporto": 600,
             "Documentários": 700, "Infantil": 800, "Comédia": 900}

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


def tem_drm(b):
    """Vê se o canal está cifrado com DRM (não toca no TiviMate). Se não der para ler, assume que não."""
    from urllib.parse import urljoin
    m = [l for l in b if l.startswith("#EXTVLCOPT:http-user-agent=")]
    ua = m[0].split("=", 1)[1] if m else UA
    try:
        final, texto = ler_m3u8(b[-1], ua)
        if "#EXT-X-STREAM-INF" in texto:
            var = next(l for l in texto.splitlines() if l and not l.startswith("#"))
            final, texto = ler_m3u8(urljoin(final, var.strip()), ua)
        if "#EXT-X-ENDLIST" in texto:  # não é um direto (gravação parada)
            return True
        return bool(re.search(r"#EXT-X-KEY:.*(SAMPLE-AES|skd://|com\.widevine|com\.microsoft\.playready)", texto))
    except Exception:
        return False


def tvg_id(b):
    m = re.search(r'tvg-id="([^"]*)"', b[0])
    return m.group(1) if m else ""


def por_atributo(b, nome_attr, valor):
    cab, n = b[0].split(",", 1)
    cab = re.sub(rf' ?{nome_attr}="[^"]*"', "", cab)
    cab = cab.replace("#EXTINF:-1", f'#EXTINF:-1 {nome_attr}="{valor}"', 1)
    b[0] = f"{cab},{n}"


def normal(t):
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode().lower()
    t = re.sub(r"\.(pt|br|ao|mz|cv)\b", "", t)
    t = re.sub(r"\b(hd|fhd|sd|uhd|4k|tv)\b", "", t)
    return re.sub(r"[^a-z0-9]", "", t)


def acrescentar_logotipos(blocos_finais):
    """Logótipos da base de dados do iptv-org (pelo tvg-id do canal)."""
    try:
        logos = {}
        for r in csv.DictReader(io.StringIO(get(f"{RAW}/database/master/data/logos.csv"))):
            if r.get("in_use", "TRUE") != "TRUE" or r["format"] not in ("PNG", "JPEG", "SVG", "WebP"):
                continue
            atual = logos.get(r["channel"])
            # prefere logótipos sem feed específico e com fundo (PNG) mais largos
            chave = (r["feed"] == "", r["format"] == "PNG", int(r["width"] or 0))
            if not atual or chave > atual[0]:
                logos[r["channel"]] = (chave, r["url"])
    except Exception as e:
        print(f"aviso: logótipos indisponíveis: {e}")
        return
    n = 0
    for b in blocos_finais:
        canal = tvg_id(b).split("@")[0]
        if canal in logos:
            por_atributo(b, "tvg-logo", logos[canal][1])
            n += 1
    print(f"logótipos: {n} de {len(blocos_finais)}")


def acrescentar_epg(blocos_finais):
    """Junta guias públicos, liga-os aos canais pelo nome e grava um epg.xml.gz só com os nossos canais."""
    import gzip
    import xml.etree.ElementTree as ET

    canais_epg = {}   # nome normalizado -> (id, elemento <channel>)
    programas = {}    # id -> [elementos <programme>]
    fontes_ok = []
    for url in EPG_FONTES:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            dados = urllib.request.urlopen(req, timeout=180).read()
            if dados[:2] == b"\x1f\x8b":
                dados = gzip.decompress(dados)
            raiz = ET.fromstring(dados)
        except Exception as e:
            print(f"aviso: EPG {url} indisponível: {e}")
            continue
        fontes_ok.append(url)
        for c in raiz.findall("channel"):
            cid = c.get("id")
            nomes = [d.text or "" for d in c.findall("display-name")] + [cid.rsplit(".", 1)[0] if cid else ""]
            for nm in nomes:
                k = normal(nm)
                if k and k not in canais_epg:
                    canais_epg[k] = (cid, c)
        for p in raiz.findall("programme"):
            programas.setdefault(p.get("channel"), []).append(p)

    ligados, sem_guia = {}, []
    for b in blocos_finais:
        n = b[0].split(",", 1)[1]
        k = normal(EPG_ALIASES.get(n, n))
        alvo = canais_epg.get(k) or canais_epg.get(normal(tvg_id(b).split("@")[0]))
        if alvo and programas.get(alvo[0]):
            por_atributo(b, "tvg-id", alvo[0])
            ligados[alvo[0]] = alvo[1]
            if "tvg-logo" not in b[0]:
                ic = alvo[1].find("icon")
                if ic is not None and ic.get("src"):
                    por_atributo(b, "tvg-logo", ic.get("src"))
        else:
            sem_guia.append(n)

    with open("epg-relatorio.txt", "w", encoding="utf-8") as f:
        f.write("Fontes lidas:\n" + "\n".join(fontes_ok or ["(nenhuma)"]) + "\n\n")
        f.write(f"Canais com guia: {len(ligados)}\n\nSem guia:\n" + "\n".join(sem_guia) + "\n")
    print(f"EPG: {len(ligados)} canais com guia, fontes lidas: {len(fontes_ok)}")
    if not ligados:
        return
    tv = ET.Element("tv", {"generator-info-name": "canais-tv"})
    for cid, el in ligados.items():
        tv.append(el)
    for cid in ligados:
        for p in programas[cid]:
            tv.append(p)
    with gzip.open("epg.xml.gz", "wb") as f:
        f.write(b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(tv, encoding="utf-8"))


def blocos_radios():
    import json
    logos = {}
    try:
        url = ("https://de1.api.radio-browser.info/json/stations/search?countrycode=PT&hidebroken=true"
               "&order=clickcount&reverse=true&limit=400")
        for e in json.loads(get(url)):
            k = normal(e.get("name", ""))
            if e.get("favicon") and k not in logos:
                logos[k] = e["favicon"]
    except Exception as e:
        print(f"aviso: logótipos das rádios indisponíveis: {e}")
    out = []
    for nome_r, url in RADIOS:
        k = normal(nome_r)
        logo = logos.get(k) or next((v for kk, v in logos.items() if kk.startswith(k)), "")
        attr = f' tvg-logo="{logo}"' if logo else ""
        out.append([f'#EXTINF:-1 radio="true"{attr} group-title="Rádios",{nome_r}', url])
    print(f"rádios: {len(out)}")
    return out


def numerar(blocos_finais):
    contadores = {}
    for b in blocos_finais:
        g = re.search(r'group-title="([^"]*)"', b[0]).group(1)
        chave = "Portugal" if g.startswith("Portugal - ") and g != "Portugal - Outros" else g
        n = contadores.get(chave, NUMERACAO.get(chave, 950))
        contadores[chave] = n + 1
        por_atributo(b, "tvg-chno", str(n))


PAGES = "https://vedderpt.github.io/canais-tv"
PASTA_FIXOS = "c"


def ler_m3u8(url, ua):
    req = urllib.request.Request(url, headers={"User-Agent": ua})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.geturl(), r.read(200000).decode("utf-8", "replace")


def absolutos(texto, base):
    from urllib.parse import urljoin
    out = []
    for linha in texto.splitlines():
        if linha and not linha.startswith("#"):
            linha = urljoin(base, linha.strip())
        elif 'URI="' in linha:
            linha = re.sub(r'URI="([^"]+)"', lambda m: f'URI="{urljoin(base, m.group(1))}"', linha)
        out.append(linha)
    return "\n".join(out) + "\n"


def links_fixos(blocos_finais):
    """Cada canal passa a apontar para um link fixo no GitHub Pages (c/<canal>.m3u8).

    O conteúdo desse ficheiro é que muda quando a emissora muda de endereço, por isso a lista
    que está na TV nunca precisa de ser recarregada para apanhar correções.
    Se um canal não puder ser lido daqui (bloqueio geográfico) e ainda não tiver ficheiro,
    fica com o endereço direto.
    """
    import os
    os.makedirs(PASTA_FIXOS, exist_ok=True)
    usados = set()
    tarefas = []
    for b in blocos_finais:
        n = b[0].split(",", 1)[1]
        slug = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", n).encode("ascii", "ignore").decode().lower()).strip("-") or "canal"
        base_slug, i = slug, 2
        while slug in usados:
            slug = f"{base_slug}-{i}"
            i += 1
        usados.add(slug)
        m = [l for l in b if l.startswith("#EXTVLCOPT:http-user-agent=")]
        ua = m[0].split("=", 1)[1] if m else UA
        tarefas.append((b, slug, b[-1], ua))

    def tratar(t):
        b, slug, url, ua = t
        caminho = f"{PASTA_FIXOS}/{slug}.m3u8"
        try:
            final, texto = ler_m3u8(url, ua)
            if not texto.lstrip().startswith("#EXTM3U"):
                raise ValueError("não é HLS")
            if "#EXT-X-ENDLIST" in texto:
                raise ValueError("não é um direto")
            if "#EXT-X-STREAM-INF" in texto:
                conteudo = absolutos(texto, final)
            else:  # lista de segmentos ao vivo: aponta para ela
                conteudo = f"#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=2500000\n{final}\n"
            with open(caminho, "w", encoding="utf-8") as f:
                f.write(conteudo)
            return "novo"
        except Exception:
            return "antigo" if os.path.exists(caminho) else "direto"

    with ThreadPoolExecutor(max_workers=32) as ex:
        estados = list(ex.map(tratar, tarefas))
    for (b, slug, url, ua), est in zip(tarefas, estados):
        if est != "direto":
            b[-1] = f"{PAGES}/{PASTA_FIXOS}/{slug}.m3u8"
    print("links fixos:", {k: estados.count(k) for k in set(estados)})
    with open("links-relatorio.txt", "w", encoding="utf-8") as f:
        for (b, slug, url, ua), est in zip(tarefas, estados):
            f.write(f"{est}\t{slug}\t{url}\n")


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
        if not opcoes and alvo in RESERVA:
            print(f"aviso: {alvo} não está nas fontes; uso a entrada de reserva")
            opcoes = [list(RESERVA[alvo])]
        if not opcoes:
            print(f"aviso: {alvo} não encontrado nas fontes")
            continue
        # mantém as linhas de opções (user-agent, referrer) do canal original
        extra = [opcoes[0][:-1] + [u] for u in CORRECOES.get(alvo, [])]
        opcoes = extra + opcoes
        sem_drm = [b for b in opcoes if not tem_drm(b)]
        opcoes = sem_drm or opcoes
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

    def religioso(n, b):
        m = re.search(r'tvg-id="([^"@]*)', b[0])
        info = cats.get(m.group(1) if m else "")
        if info and "religious" in info["categories"].split(";"):
            return True
        return bool(RELIGIOSOS.search(n))

    antes = len(candidatos)
    candidatos = [t for t in candidatos if not religioso(t[1], t[2])]
    print(f"canais religiosos retirados: {antes - len(candidatos)}")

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
    blocos_finais = [b for _, b in saida]
    acrescentar_logotipos(blocos_finais)
    acrescentar_epg(blocos_finais)
    links_fixos(blocos_finais)
    radios = blocos_radios()
    # rádios a seguir aos canais portugueses
    pos = max((i for i, b in enumerate(blocos_finais) if 'group-title="Portugal' in b[0]), default=-1) + 1
    blocos_finais[pos:pos] = radios
    numerar(blocos_finais)
    linhas = [f'#EXTM3U url-tvg="{EPG_URL}" x-tvg-url="{EPG_URL}"']
    for b in blocos_finais:
        linhas += b
    with open("canais.m3u", "w", encoding="utf-8") as f:
        f.write("\n".join(linhas) + "\n")


if __name__ == "__main__":
    main()
