import re
from dataclasses import dataclass, field

INTENTS = (
    "search", "price_max", "price_min", "in_stock", "recommend", "popular",
    "top_rated", "compare", "personal", "cart", "greeting", "help", "thanks", "smalltalk", "general", "math", "unknown",
)


_KK_LETTERS = set("әғқңөұүһі")
_KK_WORDS = {
    "керек", "арзан", "тауар", "тауарлар", "ең", "дейін", "бастап", "сатушы", "маған", "сатып",
    "ма", "ме", "мен", "және", "тиімді", "бар", "жоқ", "қандай", "ұсын", "көрсет", "тап", "барма",
}


def detect_language(text):
    low = text.lower()
    cyr = sum(1 for ch in low if "а" <= ch <= "я" or ch in "ё" or ch in _KK_LETTERS)
    lat = sum(1 for ch in low if "a" <= ch <= "z")
    if any(ch in _KK_LETTERS for ch in low):
        return "kk"
    if cyr == 0 and lat == 0:
        return "ru"
    if cyr:
        words = set(tokenize(low))
        strong = {"керек", "тауар", "тауарлар", "дейін", "бастап", "рахмет", "салем", "салам", "барма", "жоқ"}
        return "kk" if len(words & _KK_WORDS) >= 2 or words & strong else "ru"
    return "en"


_TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def normalize(text):
    return " ".join(text.lower().replace("ё", "е").split())


def tokenize(text):
    return _TOKEN_RE.findall(normalize(text))


def stem(word):
    if word.isdigit() or len(word) <= 4:
        return word
    return word[: max(4, len(word) - 2)]


KEYWORDS = {
    "compare": [
        "сравн", "compare", "comparison", "vs", "versus", "разниц", "отлича", "отличие", "difference",
        "differ", "салыстыр", "айырмашы", "что лучше", "кто лучше", "which is better", "which one is better",
        "better option", "қайсысы жақсы", "қайсысы",
    ],
    "price_max": [
        "самый дорог", "самые дорог", "самое дорог", "самую дорог", "самого дорог", "дороже всего",
        "most expensive", "priciest", "highest price", "ең қымбат", "максимальная цена",
    ],
    "price_min": [
        "самый дешев", "самые дешев", "самое дешев", "самую дешев", "самого дешев", "дешевле всего",
        "cheapest", "least expensive", "lowest price", "ең арзан", "минимальная цена", "самый бюджетн",
    ],
    "cart": ["корзин", "cart", "себет", "себеттегі"],
    "personal": [
        "для меня", "мне подойд", "мне подходит", "мои покупк", "моим покупк", "моих покупк",
        "истори покупок", "историю покупок", "истории покупок", "история покупок", "персональн",
        "for me", "my purchase", "my order", "purchase history", "based on my", "personal",
        "мен үшін", "менің сатып", "сатып алғандарым", "маған лайық",
    ],
    "popular": [
        "популяр", "хит", "хиты", "бестселлер", "чаще всего покупают", "часто покупают", "больше всего покупают",
        "most popular", "best seller", "bestseller", "best-selling", "best selling", "top selling",
        "top-selling", "sell the most", "танымал", "көп сатыл", "жиі сатып", "жиі алат",
    ],
    "top_rated": [
        "рейтинг", "лучшие оценк", "лучшими оценк", "высокие оценк", "высокой оценк", "высоким рейтинг",
        "лучшие отзыв", "хорошие отзыв", "лучшими отзыв", "best rated", "top rated", "top-rated",
        "highest rated", "best ratings", "best customer ratings", "best reviews", "rated", "rating",
        "ratings", "по отзыв", "отзыв", "оценкам", "reviews", "reviewed", "рейтингі", "жоғары бағаланған",
        "жақсы пікір", "пікірлері жақсы", "пікір", "бағаланған",
    ],
    "recommend": [
        "посовет", "советуешь", "советуете", "рекоменд", "порекоменд", "что взять", "что выбрать",
        "что купить", "подбери", "подберите", "подобрать", "recommend", "suggest", "advise", "advice",
        "what should i buy", "which should i", "what to buy", "ұсын", "ұсыныс", "кеңес", "таңдап", "не алсам",
    ],
    "in_stock": [
        "в наличии", "наличии", "есть в продаже", "доступны", "доступные", "доступен", "in stock",
        "available", "availability", "қоймада", "бар ма", "барма", "қолжетімді", "сатылымда",
    ],
    "search": [
        "найди", "найти", "найдите", "покажи", "покажите", "показать", "поиск", "ищу", "есть ли",
        "хочу", "нужен", "нужна", "нужно", "нужны", "find", "show", "search", "looking for", "look for",
        "i want", "i need", "need", "list", "тап", "тауып", "көрсет", "іздеу", "керек", "қажет",
    ],
    "help": [
        "помощь", "помоги", "что ты умеешь", "что умеешь", "как пользоваться", "help", "what can you",
        "how to use", "көмек", "не істей аласың", "не істейсің",
    ],
    "thanks": ["спасибо", "благодар", "рахмет", "thank", "thanks", "thx"],
    "smalltalk": [
        "как дела", "как ты", "как жизнь", "как поживаешь", "как настроение", "кто ты", "ты кто",
        "что ты такое", "ты бот", "ты робот", "ты человек", "как тебя зовут", "что делаешь", "чем занят",
        "how are you", "how is it going", "how's it going", "who are you", "what are you", "are you a bot",
        "are you human", "what's your name", "what is your name", "what's up", "қалайсың", "қалың қалай",
        "жағдай қалай", "жағдайың қалай", "сен кімсің", "атың кім", "не істеп жатырсың",
    ],
    "greeting": [
        "привет", "здравств", "добрый день", "добрый вечер", "доброе утро", "салем", "сәлем", "салам",
        "hello", "hi", "hey", "good morning", "good evening", "қайырлы", "ассалаумағалейкум",
    ],
}

PRIORITY = (
    "compare", "price_max", "price_min", "cart", "personal", "popular", "top_rated",
    "recommend", "in_stock", "search", "help", "smalltalk", "thanks", "greeting",
)

PURPOSES = {
    "study": ["учеб", "учит", "студент", "школ", "study", "studying", "student", "school", "university",
              "университет", "оқу", "оқуға", "студентке", "мектеп"],
    "work": ["работ", "офис", "work", "office", "business", "жұмыс"],
    "gaming": ["игр", "игров", "gaming", "game", "games", "gamer", "ойын"],
    "gift": ["подар", "gift", "present", "сыйлық"],
}
VALUE_PURPOSES = {"study", "work"}

BUDGET_WORDS = ["недорог", "дешев", "бюджетн", "эконом", "cheap", "budget", "affordable", "inexpensive",
                "арзан", "тиімді"]
QUALITY_WORDS = ["качеств", "надежн", "лучш", "quality", "reliable", "best", "сапалы", "жақсы"]

FOLLOWUPS = {
    "cheaper": ["дешевле", "подешевле", "cheaper", "less expensive", "арзанырақ", "арзанын"],
    "pricier": ["дороже", "подороже", "more expensive", "pricier", "қымбатырақ"],
    "more": ["еще", "ещё", "больше вариантов", "другие", "more", "others", "other options", "тағы", "басқа"],
    "similar": ["похож", "аналог", "similar", "alike", "alternatives", "ұқсас"],
}

ORDINALS = {
    "первый": 1, "первого": 1, "первое": 1, "первая": 1, "первую": 1, "первым": 1,
    "второй": 2, "второго": 2, "второе": 2, "вторая": 2, "вторую": 2, "вторым": 2,
    "третий": 3, "третьего": 3, "третье": 3, "третья": 3, "третью": 3, "третьим": 3,
    "четвертый": 4, "четвертого": 4, "четвертая": 4, "четвертую": 4,
    "first": 1, "second": 2, "third": 3, "fourth": 4, "1st": 1, "2nd": 2, "3rd": 3, "4th": 4,
    "бірінші": 1, "екінші": 2, "үшінші": 3, "төртінші": 4,
}

STOP = {
    "мне", "меня", "мой", "мои", "моя", "пожалуйста", "какой", "какие", "какая", "какое", "каких", "что",
    "есть", "ли", "у", "вас", "в", "во", "на", "с", "со", "и", "или", "для", "по", "от", "до", "под",
    "самый", "самые", "самая", "самое", "лучший", "лучшие", "лучшая", "товар", "товары", "товаров",
    "товара", "сейчас", "магазин", "магазине", "продукт", "продукты", "вы", "ты", "можно", "а", "а",
    "из", "это", "эти", "как", "где", "который", "которые", "между", "цена", "цене", "ценой", "стоимость",
    "тенге", "тг", "kzt", "тыс", "тысяч", "млн", "свыше", "выше", "более", "менее", "меньше", "ниже",
    "не", "дороже", "дешевле", "чем", "всего", "все", "всё", "бы", "мы", "они", "он", "она", "его",
    "продавца", "продавец", "продавцу", "продавцов", "компании", "категории", "категория",
    "нибудь", "то", "что-то", "подойдет", "подойдут", "подходит", "моей", "моих", "мою", "моем",
    "моему", "бюджет", "бюджетом", "вариант", "варианты", "штук", "мной", "нам",
    "something", "anything", "suitable", "options", "option", "bought", "i", "we", "us",
    "об", "о", "про", "about", "их", "them", "these", "those", "оларды", "мына", "мынаны", "ones", "one", "stuff", "things",
    "бірдеңе", "бірнәрсе",
    "me", "my", "please", "what", "which", "is", "are", "do", "you", "the", "a", "an", "of", "in",
    "on", "with", "for", "to", "from", "under", "below", "over", "above", "between", "and", "or",
    "most", "best", "products", "product", "items", "item", "currently", "now", "any", "some", "price",
    "prices", "cost", "tenge", "less", "more", "than", "up", "it", "them", "that", "this", "there",
    "have", "has", "can", "store", "shop", "seller", "sellers", "by", "category", "good", "k",
    "маған", "мен", "бар", "ма", "ме", "қандай", "қай", "ең", "жақсы", "тауар", "тауарлар", "қазір",
    "теңге", "бағасы", "баға", "дейін", "бастап", "аралығында", "арасында", "сатушы", "сатушыдан",
    "және", "мың", "үшін", "бағамен", "жоғары", "төмен",
}

SELLER_WORDS = ["продав", "магазин", "компани", "seller", "store", "shop", "vendor", "сатушы", "дүкен"]


def _matches(keyword, text, tokens):
    if " " in keyword:
        return f" {keyword}" in f" {text}"
    if len(keyword) <= 3:
        return keyword in tokens
    return any(t.startswith(keyword) for t in tokens)


def _matched_words(keyword, tokens):
    if " " in keyword:
        return set(keyword.split()) | {t for t in tokens for w in keyword.split() if len(w) > 3 and t.startswith(w)}
    if len(keyword) <= 3:
        return {keyword}
    return {t for t in tokens if t.startswith(keyword)}


_UNIT_AFTER = re.compile(
    r"^\s*(?:(?:mah|мач|gb|гб|tb|тб|mb|мб|mp|мп|гц|hz|w|вт|дюйм\w*|inch\w*|мм|mm|см|cm|кг|kg|л|ml|мл|шт)(?![^\W\d_])|[\"%])",
    re.I,
)
_NUMBER_RE = re.compile(
    r"(?<![\w.])(\d{1,3}(?:[ \u00a0\u202f.,]\d{3})+|\d+(?:[.,]\d+)?)\s*"
    r"(k|к|тыс\.?|тысяч\w*|thousand|мың|млн|million|mln)?(?![\w])",
    re.I,
)
_CURRENCY = ("₸", "тг", "тенге", "теңге", "kzt", "tenge", "тңг")
_MAX_BEFORE = ("до", "под", "дешевле", "ниже", "менее", "меньше", "максимум", "макс", "max", "under",
               "below", "less", "cheaper", "within", "upto", "бюджет", "budget", "пределах", "не дороже")
_MIN_BEFORE = ("от", "свыше", "выше", "более", "больше", "дороже", "from", "over", "above", "more",
               "minimum", "min", "starting", "минимум")
_MAX_AFTER = ("дейін", "шейін", "дейінгі", "төмен", "арзан")
_MIN_AFTER = ("бастап", "жоғары", "астам", "қымбат")
_RANGE_WORDS = ("между", "between", "аралығ", "арасында")


def parse_prices(text):
    low = normalize(text)
    found = []
    for m in _NUMBER_RE.finditer(low):
        raw, mult = m.group(1), (m.group(2) or "").lower()
        if _UNIT_AFTER.match(low[m.end(1):]):
            continue
        digits = re.sub(r"[ \u00a0\u202f]", "", raw)
        if re.fullmatch(r"\d{1,3}([.,]\d{3})+", digits):
            digits = re.sub(r"[.,]", "", digits)
        try:
            value = float(digits.replace(",", "."))
        except ValueError:
            continue
        if mult in ("k", "к", "тыс", "тыс.", "thousand", "мың") or mult.startswith("тысяч"):
            value *= 1000
        elif mult in ("млн", "million", "mln"):
            value *= 1_000_000

        before = low[: m.start()].split()[-3:]
        after_text = low[m.end():]
        after = after_text.split()[:2]
        before_join = " ".join(before)
        currency = any(after_text.lstrip().startswith(c) for c in _CURRENCY) or "₸" in after_text[:3]
        kind = None
        if before and (before[-1] in _MAX_BEFORE or "не дороже" in before_join or "up to" in before_join
                       or "less than" in before_join or "cheaper than" in before_join):
            kind = "max"
        elif before and before[-1] in _MIN_BEFORE or "more than" in before_join:
            kind = "min"
        if any(a.startswith(w) for a in after for w in _MAX_AFTER):
            kind = "max"
        elif any(a.startswith(w) for a in after for w in _MIN_AFTER) or any(
            a.endswith(("нан", "нен", "дан", "ден", "тан", "тен")) and "жоғары" in after_text[:40] for a in after[:1]
        ):
            kind = "min"
        qualifies = kind is not None or currency or bool(mult) or value >= 10000
        if not qualifies or value <= 0:
            continue
        found.append({"value": value, "kind": kind, "raw": m.group(0).strip(), "mult": mult})

    price_min = price_max = None
    if not found:
        return None, None, []
    mult_factor = next((f["value"] / float(re.sub(r"[^\d.]", "", f["raw"].split()[0].replace(",", ".")) or 1)
                        for f in found if f["mult"]), None)
    if mult_factor:
        for f in found:
            if not f["mult"] and f["value"] < 1000:
                f["value"] *= mult_factor
    is_range = any(w in low for w in _RANGE_WORDS) or re.search(r"\d\s*[-–—]\s*\d", low)
    if len(found) >= 2 and (is_range or all(f["kind"] is None for f in found)):
        values = sorted(f["value"] for f in found[:2])
        return values[0], values[1], [f["raw"] for f in found[:2]]
    for f in found:
        if f["kind"] == "min":
            price_min = f["value"]
        else:
            price_max = f["value"]
    if price_min is not None and price_max is not None and price_min > price_max:
        price_min, price_max = price_max, price_min
    return price_min, price_max, [f["raw"] for f in found]


@dataclass
class Parsed:
    text: str
    lang: str
    intent: str
    tokens: list
    content: list
    price_min: float = None
    price_max: float = None
    purpose: str = None
    prefer: str = None
    followup: str = None
    ordinals: list = field(default_factory=list)
    compare_parts: list = field(default_factory=list)
    wants_seller: bool = False
    all_intents: list = field(default_factory=list)
    source: str = "rules"


_SPLIT_RE = re.compile(r"\s(?:и|или|vs\.?|versus|and|or|с|со|with|мен|және|пен|бен|against|против|or)\s|,|;")


_MATH_WORDS = re.compile(
    r"^(сколько будет|сколько|посчитай|вычисли|реши|what is|what's|calculate|compute|solve|қанша болады|есепте)\s*", re.I)
_MATH_RE = re.compile(r"^[\d\s.,+\-*/×÷x:^()]+$")


def math_expression(text):
    expr = _MATH_WORDS.sub("", normalize(text)).rstrip("?=! ").strip()
    if not expr or not _MATH_RE.match(expr) or not re.search(r"\d\s*[-+*/×÷x:^]\s*[\d(]", expr):
        return None
    return expr


def parse(text):
    if math_expression(text):
        return Parsed(text=normalize(text), lang=detect_language(text), intent="math", tokens=tokenize(text),
                      content=[], all_intents=["math"])
    text = normalize(text)
    tokens = tokenize(text)
    lang = detect_language(text)

    matched, consumed = [], set()
    for intent in PRIORITY:
        for kw in KEYWORDS[intent]:
            if _matches(kw, text, tokens):
                if intent not in matched:
                    matched.append(intent)
                consumed |= _matched_words(kw, tokens)

    price_min, price_max, price_raw = parse_prices(text)
    price_words = {w for raw in price_raw for w in tokenize(raw)}

    purpose = None
    for name, words in PURPOSES.items():
        if any(_matches(w, text, tokens) for w in words):
            purpose = name
            consumed |= {t for t in tokens for w in words if (len(w) <= 3 and t == w) or (len(w) > 3 and t.startswith(w))}
            break

    prefer = None
    if any(_matches(w, text, tokens) for w in BUDGET_WORDS) or purpose in VALUE_PURPOSES:
        prefer = "value"
    elif any(_matches(w, text, tokens) for w in QUALITY_WORDS):
        prefer = "quality"
    budget_tokens = {t for t in tokens for w in BUDGET_WORDS if t.startswith(w)}

    followup = None
    for name, words in FOLLOWUPS.items():
        hit = [w for w in words if _matches(w, text, tokens)]
        if hit:
            followup = name
            for w in hit:
                consumed |= _matched_words(w, tokens)
            break

    ordinals = [ORDINALS[t] for t in tokens if t in ORDINALS]
    wants_seller = any(t.startswith(w) for t in tokens for w in SELLER_WORDS)

    content = [
        t for t in tokens
        if t not in STOP and not t.startswith(("теңге", "тенге", "kzt")) and t not in consumed and t not in price_words and t not in budget_tokens
        and t not in ORDINALS and not any(t.startswith(w) for w in SELLER_WORDS)
        and (len(t) >= 2 or t.isdigit())
    ]

    intent = matched[0] if matched else ("search" if content or price_min or price_max else "unknown")
    if intent in ("greeting", "thanks", "help", "smalltalk") and (content or price_min or price_max):
        intent = "search"
    if intent == "personal" and "recommend" in matched and content:
        intent = "recommend"

    compare_parts = []
    if intent == "compare":
        rest = text
        for kw in KEYWORDS["compare"]:
            if " " in kw:
                rest = rest.replace(kw, " ")
        for chunk in _SPLIT_RE.split(f" {rest} "):
            words = [t for t in tokenize(chunk) if t not in STOP and t not in consumed and t not in ORDINALS]
            if words:
                compare_parts.append(words)

    return Parsed(
        text=text, lang=lang, intent=intent, tokens=tokens, content=content,
        price_min=price_min, price_max=price_max, purpose=purpose, prefer=prefer,
        followup=followup, ordinals=ordinals, compare_parts=compare_parts,
        wants_seller=wants_seller, all_intents=matched,
    )
