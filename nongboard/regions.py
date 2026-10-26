"""산지명 표기 통일.

같은 도가 원천에 여러 이름으로 들어온다(충남/충청남도, 경기/경기도, 전라남도/전남광주통합특별시).
도 단위는 짧은 이름 하나로, 시군은 「도 + 시군」으로 묶는다.
"""
PROVINCE = (
    ("강원", "강원"), ("충청북", "충북"), ("충북", "충북"), ("충청남", "충남"), ("충남", "충남"),
    ("경기", "경기"), ("전남", "전남"), ("전라남", "전남"), ("전북", "전북"), ("전라북", "전북"),
    ("경상북", "경북"), ("경북", "경북"), ("경상남", "경남"), ("경남", "경남"), ("제주", "제주"),
    ("서울", "서울"), ("인천", "인천"), ("대전", "대전"), ("대구", "대구"), ("광주", "광주"),
    ("부산", "부산"), ("울산", "울산"), ("세종", "세종"),
)


def province(plor_nm: str | None) -> str:
    first = (plor_nm or "").split()[0] if (plor_nm or "").split() else ""
    return next((short for prefix, short in PROVINCE if first.startswith(prefix)), first or "(미상)")


def county(plor_nm: str | None) -> str:
    parts = (plor_nm or "").split()
    if not parts:
        return "(미상)"
    return f"{province(plor_nm)} {parts[1]}" if len(parts) > 1 else province(plor_nm)
