#!/usr/bin/env python3
"""
Auto-sync & label Cloudflare preferred/ProxyIP lists for CFNext.
Pure Python standard library (zero pip dependencies).
"""

import json
import os
import re
import time
import urllib.request
import urllib.error

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

SOURCE_776771 = "https://776771.xyz/all.txt"

ISP_SOURCES = [
    ("Meishero电信", "电信", "https://raw.githubusercontent.com/meishero/cf-bestip/refs/heads/main/best_ip_dianxin.txt", 20),
    ("MJZ电信", "电信", "https://cf.junzhen.qzz.io/best_ips_bj.txt", 15),
    ("LZ电信", "电信", "https://raw.githubusercontent.com/love-ztm/cfip/refs/heads/main/best_ips.txt", 10),
    ("MJZ联通", "联通", "https://cf.junzhen.qzz.io/best_ips.txt", 15),
    ("LZ联通", "联通", "https://raw.githubusercontent.com/love-ztm/cfip/refs/heads/main/ubest_ips.txt", 10),
    ("Meishero移动", "移动", "https://raw.githubusercontent.com/meishero/cf-bestip/refs/heads/main/best_ip_yidong.txt", 20),
    ("SS移动", "移动", "https://raw.githubusercontent.com/svip-s/cloudflare_ip/refs/heads/main/best_ips.txt", 15),
]

LINE_RE = re.compile(r"^(\d{1,3}(?:\.\d{1,3}){3})(?::(\d{1,5}))?#(.+)$")


def http_get(url: str, timeout: int = 12) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def batch_lookup_ip_api(ips: list[str]) -> dict[str, dict]:
    result: dict[str, dict] = {}
    url = "http://ip-api.com/batch?fields=status,query,countryCode,isp,org,as,hosting"
    for i in range(0, len(ips), 100):
        chunk = ips[i : i + 100]
        payload = json.dumps(chunk).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            method="POST",
            headers={"Content-Type": "application/json", "User-Agent": UA},
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict) and item.get("query"):
                        result[item["query"]] = item
        except Exception as exc:
            print(f"[warn] ip-api batch failed for chunk {i}: {exc}")
        if i + 100 < len(ips):
            time.sleep(1.5)
    return result


def classify_ip(info: dict | None) -> tuple[str, str]:
    if not info or info.get("status") != "success":
        return "未知", "Unknown"

    isp = str(info.get("isp") or "")
    org = str(info.get("org") or "")
    asn = str(info.get("as") or "")
    raw = f"{isp} | {org} | {asn}"
    is_hosting = bool(info.get("hosting"))

    rules = [
        (r"Tencent|Aceville|ComsenzNet|AS132203|AS45090", "机房", "腾讯云"),
        (r"Alibaba|Aliyun|AS45102", "机房", "阿里云"),
        (r"Oracle|AS31898", "机房", "甲骨文"),
        (r"Google|AS15169|AS396982", "机房", "GCP"),
        (r"Microsoft|AS8075", "机房", "Azure"),
        (r"Amazon|AWS|AS16509|AS14618", "机房", "AWS"),
        (r"IT7|Bandwagon|AS25820", "机房", "搬瓦工"),
        (r"DigitalOcean|AS14061", "机房", "DO"),
        (r"Vultr|Choopa|AS20473", "机房", "Vultr"),
        (r"Linode|Akamai|AS63949", "机房", "Linode"),
        (r"Hurricane Electric|AS6939", "机房", "HE"),
        (r"Hetzner|AS24940", "机房", "Hetzner"),
        (r"OVH|AS16276", "机房", "OVH"),
        (r"IMSBiz", "商宽", "香港HKT商宽"),
        (r"Netvigator|Hong Kong Telecommunications|PCCW|HKT", "家宽", "香港HKT"),
        (r"Hong Kong Broadband|HKBN", "家宽", "香港HKBN"),
        (r"HGC|Hutchison", "家宽", "香港HGC"),
        (r"Chunghwa|HiNet", "家宽", "台湾中华电信"),
        (r"SoftBank|BBTEC", "家宽", "日本SoftBank"),
        (r"KDDI|NTT|OCN", "家宽", "日本宽带"),
        (r"KT Corporation|SK Broadband|LG Uplus", "家宽", "韩国宽带"),
    ]
    for pattern, kind, short in rules:
        if re.search(pattern, raw, re.IGNORECASE):
            return kind, short

    kind = "机房" if is_hosting else "家宽"
    short = (isp or org or "Unknown").strip()
    short = re.sub(r"[|#\r\n]+", " ", short)[:24].strip()
    return kind, short


def safe_write(path: str, lines: list[str]) -> None:
    if not lines:
        print(f"[skip] {path}: empty result, keeping existing file")
        return
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(lines) + "\n")
    print(f"[ok] wrote {path} ({len(lines)} lines)")


def fetch_776771() -> tuple[list[str], list[str]]:
    try:
        text = http_get(SOURCE_776771)
    except Exception as exc:
        print(f"[warn] fetch {SOURCE_776771} failed: {exc}")
        return [], []

    parsed = []
    seen = set()
    for line in text.splitlines():
        m = LINE_RE.match(line.strip())
        if not m:
            continue
        ip, port, rem = m.group(1), m.group(2) or "443", m.group(3).strip()
        key = f"{ip}:{port}"
        if key in seen:
            continue
        seen.add(key)
        parsed.append((ip, port, rem.replace("|", "-")))

    if not parsed:
        return [], []

    ip_map = batch_lookup_ip_api([x[0] for x in parsed])
    all_lines: list[str] = []
    home_lines: list[str] = []

    for ip, port, rem in parsed:
        kind, short = classify_ip(ip_map.get(ip))
        entry = f"{ip}:{port}#{rem} [{kind}-{short}]"
        all_lines.append(entry)
        if kind in ("家宽", "商宽"):
            home_lines.append(entry)

    return all_lines, home_lines


def fetch_isp_sources() -> list[str]:
    out: list[str] = []
    seen = set()
    for tag, isp_name, url, limit in ISP_SOURCES:
        try:
            text = http_get(url)
        except Exception as exc:
            print(f"[warn] fetch {tag} failed: {exc}")
            continue

        cnt = 0
        for line in text.splitlines():
            m = LINE_RE.match(line.strip())
            if not m:
                continue
            ip, port, rem = m.group(1), m.group(2) or "443", m.group(3).strip()
            key = f"{ip}:{port}"
            if key in seen:
                continue
            seen.add(key)
            clean_rem = rem.replace("|", "-").strip()
            out.append(f"{ip}:{port}#{clean_rem}-{isp_name}")
            cnt += 1
            if cnt >= limit:
                break
        print(f"[info] {tag}: {cnt} lines")
    return out


def main() -> None:
    labeled_776771, home_776771 = fetch_776771()
    isp_lines = fetch_isp_sources()

    safe_write("776771-all.txt", labeled_776771)
    safe_write("776771-home.txt", home_776771)
    safe_write("isp-all.txt", isp_lines)

    merged: list[str] = []
    seen_addr = set()
    for line in labeled_776771 + isp_lines:
        addr = line.split("#", 1)[0]
        if addr not in seen_addr:
            seen_addr.add(addr)
            merged.append(line)
    safe_write("all.txt", merged)


if __name__ == "__main__":
    main()
