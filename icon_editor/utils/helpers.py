from PIL import Image


def get_resample_by_name(name: str):
    lname = (name or "").lower()
    try:
        Resampling = Image.Resampling  # type: ignore
        if lname == "nearest":
            return Resampling.NEAREST
        elif lname == "bilinear":
            return Resampling.BILINEAR
        elif lname == "bicubic":
            return Resampling.BICUBIC
        else:
            return Resampling.LANCZOS
    except Exception:
        if lname == "nearest":
            return Image.NEAREST
        elif lname == "bilinear":
            return Image.BILINEAR
        elif lname == "bicubic":
            return Image.BICUBIC
        else:
            return Image.LANCZOS


def clamp(v: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, int(v)))


def parse_sizes_list(s: str) -> list[int]:
    if not s:
        return []
    out = []
    for token in s.replace(";", ",").split(","):
        token = token.strip()
        if not token:
            continue
        try:
            val = int(token)
            if 1 <= val <= 1024:
                out.append(val)
        except Exception:
            pass
    return out
