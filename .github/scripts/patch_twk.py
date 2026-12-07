"""Make tw-kasada-pow's batch loop survive transient transport/mail failures."""
import sys
from pathlib import Path

p = Path(sys.argv[1])
s = p.read_text(encoding="utf-8")
orig_len = len(s)


def sub(old: str, new: str) -> None:
    global s
    if old not in s:
        raise SystemExit(f"anchor not found: {old[:80]!r}")
    s = s.replace(old, new, 1)


# A dropped TLS connection (WARP exit reset) must retry the account instead of
# killing the remaining slots.
sub(
    """            rc = one_round(args.proxy, args.device, dev_full, args.tz)\n""",
    """            try:
                rc = one_round(args.proxy, args.device, dev_full, args.tz)
            except Exception as e:
                print(f"[!] transport error, retry as account failure: {type(e).__name__}: {e}")
                rc = 9
""",
)

# A lost verification mail should get one fresh mailbox; only stop after a
# second consecutive timeout.
sub(
    """            if rc == 5:
                break
""",
    """            if rc == 5 and i >= 2:
                break
""",
)

# Bound the code wait so one lost mail cannot consume four minutes.
sub(
    """    code_v = fetch_code(token)
""",
    """    code_v = fetch_code(token, timeout=int(os.getenv("KG_CODE_TIMEOUT", "90")))
""",
)

# The list endpoint sometimes omits the body. Fall back to the detail endpoint
# once per message id, same as the long-running runner does.
old_fetch = r'''def fetch_code(token, timeout=240):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            d = rq.get(f"{MAIL_API}/api/v1/short/{token}/emails",
                       params={"page": 1, "per_page": 50}, timeout=15, verify=False).json()
            for m in d.get("emails", []):
                for txt in (m.get("subject") or "", m.get("body") or "", m.get("body_plain") or ""):
                    codes = re.findall(r"(?<!\d)(\d{6})(?!\d)", txt)
                    if codes:
                        return codes[0]
        except Exception:
            pass
        time.sleep(1.5)
    return None
'''
new_fetch = r'''def fetch_code(token, timeout=240):
    t0 = time.time()
    seen = set()
    while time.time() - t0 < timeout:
        try:
            d = rq.get(f"{MAIL_API}/api/v1/short/{token}/emails",
                       params={"page": 1, "per_page": 50}, timeout=15, verify=False).json()
            for m in d.get("emails", []):
                for txt in (m.get("subject") or "", m.get("body") or "", m.get("body_plain") or ""):
                    codes = re.findall(r"(?<!\d)(\d{6})(?!\d)", txt)
                    if codes:
                        return codes[0]
                mid = str(m.get("id") or "")
                if mid and mid not in seen:
                    seen.add(mid)
                    try:
                        dd = rq.get(f"{MAIL_API}/api/v1/short/{token}/emails/{mid}",
                                    timeout=15, verify=False).json()
                        for txt in (dd.get("subject") or "", dd.get("body_plain") or "",
                                    dd.get("body_html") or "", dd.get("body") or ""):
                            codes = re.findall(r"(?<!\d)(\d{6})(?!\d)", txt)
                            if codes:
                                return codes[0]
                    except Exception:
                        pass
        except Exception:
            pass
        time.sleep(1.5)
    return None
'''
sub(old_fetch, new_fetch)

p.write_text(s, encoding="utf-8")
print(f"patched {p}: {orig_len} -> {len(s)} bytes")
