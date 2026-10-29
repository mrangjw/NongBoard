"""품목표 — 화면 이름 · 경매 품목명 · KAMIS 품목명 · KAMIS 부류를 한 곳에서.

대상 = KAMIS 도매에 있고 가락시장 국산 경매에도 있는 품목(2026-10-28 대조).
  빠진 것: 쌀·찹쌀·현미·보리쌀·메밀(경매 없음), 녹두·콩·팥·참깨·들깨(경매 물량 미미),
          바나나·파인애플·오렌지·레몬·망고(수입이라 국산 경매 없음), 알배기배추(경매는 배추에 섞임).
이름이 다른 품목: 경매 「참다래(키위)」 = KAMIS 「키위」, 경매 「홍고추」 = KAMIS 「붉은고추」 등.
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Item:
    name: str            # 화면·대화에서 쓰는 이름
    category: str        # KAMIS 부류 100 식량 · 200 채소 · 300 특용 · 400 과일
    auction: str = ""    # 경매 품목명(gds_mclsf_nm). 비면 name
    kamis: str = ""      # KAMIS item_name. 비면 name
    aliases: tuple[str, ...] = field(default=())    # 같은 품목의 다른 이름(귤 → 감귤)
    varieties: tuple[str, ...] = field(default=())  # 품종 이름 → 이 품목 + 품종 힌트(애호박 → 호박, 애호박)
    whole: str = "개"  # 「한 통」이 가리키는 낱개 단위 — 배추·양배추는 포기, 수박·멜론·호박은 개

    @property
    def auction_name(self) -> str:
        return self.auction or self.name

    @property
    def kamis_name(self) -> str:
        return self.kamis or self.name


ITEMS: tuple[Item, ...] = (
    # 채소
    Item("배추", "200", whole="포기", varieties=("고랭지배추", "가을배추", "김장배추", "월동배추", "봄배추")),
    Item("무", "200", varieties=("가을무", "고랭지무", "월동무")),
    Item("양파", "200"),
    Item("대파", "200", kamis="파", aliases=("파",)),
    Item("양배추", "200", whole="포기"),
    Item("당근", "200"),
    Item("가지", "200"),
    Item("건고추", "200", aliases=("고추(건)", "마른고추")),
    Item("풋고추", "200", aliases=("고추",), varieties=("청양고추", "꽈리고추", "오이맛고추")),
    Item("홍고추", "200", kamis="붉은고추", aliases=("붉은고추",)),
    Item("피망", "200", auction="피망(단고추)"),
    Item("파프리카", "200"),
    Item("마늘", "200", kamis="깐마늘(국산)", aliases=("깐마늘", "피마늘", "통마늘")),
    Item("생강", "200"),
    Item("오이", "200", varieties=("다다기오이", "취청오이", "가시오이")),
    Item("호박", "200", varieties=("애호박", "쥬키니", "주키니")),
    Item("토마토", "200"),
    Item("방울토마토", "200", varieties=("대추방울토마토",)),
    Item("수박", "200"),
    Item("멜론", "200"),
    Item("상추", "200", varieties=("적상추", "청상추")),
    Item("시금치", "200"),
    Item("깻잎", "200"),
    Item("부추", "200"),
    Item("미나리", "200"),
    Item("얼갈이배추", "200", aliases=("얼갈이",)),
    Item("열무", "200"),
    Item("브로콜리", "200", auction="브로콜리(녹색꽃양배추)"),
    # 식량
    Item("감자", "100"),
    Item("고구마", "100", varieties=("밤고구마",)),
    # 특용
    Item("땅콩", "300"),
    Item("느타리버섯", "300", aliases=("느타리",), varieties=("애느타리",)),
    Item("새송이버섯", "300", aliases=("새송이",)),
    Item("팽이버섯", "300", aliases=("팽이",)),
    # 과일
    Item("사과", "400", varieties=("홍로", "후지", "부사", "시나노골드")),
    Item("배", "400", varieties=("신고",)),
    Item("감귤", "400", aliases=("귤", "밀감"), varieties=("노지감귤", "하우스감귤")),
    Item("단감", "400", aliases=("감",), varieties=("부유",)),
    Item("포도", "400", varieties=("샤인머스켓", "샤인머스캣", "거봉", "캠벨얼리", "캠벨")),
    Item("키위", "400", auction="참다래(키위)", aliases=("참다래",), varieties=("골드키위",)),
)

_BY_NAME = {i.name: i for i in ITEMS}
_BY_ALIAS = {a: i for i in ITEMS for a in (i.aliases + i.varieties + (i.auction_name, i.kamis_name))}
NAMES = tuple(i.name for i in ITEMS)


def find(name: str | None) -> Item | None:
    """화면 이름·경매명·KAMIS명·다른 이름 무엇으로 와도 품목을 찾는다. 「배추 10kg」처럼 뒤에 말이 붙어도 된다."""
    if not name:
        return None
    name = name.strip()
    if hit := _BY_NAME.get(name) or _BY_ALIAS.get(name):
        return hit
    head = name.split()[0]
    return _BY_NAME.get(head) or _BY_ALIAS.get(head)


def canonical(name: str) -> str:
    """품목표의 화면 이름. 표에 없으면 받은 그대로(경매·KAMIS 에서 빈 결과가 난다)."""
    hit = find(name)
    return hit.name if hit else name


def variety_hint(name: str | None) -> str | None:
    """「샤인머스켓」「애호박」처럼 품종 이름이면 그 이름을 품종 힌트로 돌려준다(「귤」 같은 다른 이름은 아니다)."""
    hit = find(name)
    if not hit or not name:
        return None
    head = name.strip().split()[0]
    return head if head in hit.varieties else None


def whole_piece(name: str | None) -> str:
    """「통」을 그 품목의 낱개 단위로. 품목을 모르면 포기(예전 동작)."""
    hit = find(name)
    return hit.whole if hit else "포기"


def get(name: str) -> Item:
    return find(name) or Item(name, "200")
