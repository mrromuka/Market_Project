import ast
import json
import logging
import operator
import re
from dataclasses import dataclass, field

from ai import intents as nlu

from . import recommendations as rec
from . import shop_data as data
from .services import money

log = logging.getLogger(__name__)

CARD_LIMIT = 6
SEARCH_POOL = 50

SYNONYMS = {
    "smartphone": ["смартфон", "телефон"], "phone": ["смартфон", "телефон"], "mobile": ["смартфон", "телефон"],
    "телефон": ["смартфон"], "смартфон": ["телефон"], "айфон": ["iphone"], "ұялы": ["смартфон", "телефон"],
    "laptop": ["ноутбук"], "notebook": ["ноутбук"], "ноутбук": ["laptop"], "компьютер": ["ноутбук"],
    "computer": ["компьютер", "ноутбук"], "macbook": ["macbook"],
    "headphone": ["наушник"], "earphone": ["наушник"], "earbud": ["наушник"], "құлаққап": ["наушник"],
    "vacuum": ["пылесос"], "шаңсорғыш": ["пылесос"], "coffee": ["кофе"], "кофе": ["coffee"],
    "book": ["книг"], "кітап": ["книг"], "accessor": ["аксессуар"], "case": ["чехол"], "cover": ["чехол"],
    "charger": ["заряд"], "mouse": ["мыш"], "bag": ["сумк"], "сөмке": ["сумк"],
    "tv": ["телевизор"], "television": ["телевизор"], "теледидар": ["телевизор"], "tablet": ["планшет"],
    "watch": ["часы"], "сағат": ["часы"], "fridge": ["холодильник"], "refrigerator": ["холодильник"],
    "тоңазытқыш": ["холодильник"], "electronic": ["электрон"], "appliance": ["техник"],
    "clothes": ["одежд"], "киім": ["одежд"], "shoe": ["обув"],
}

GAMING_PATTERNS = ["игров", "gaming", "rtx"]


T = {
    "ru": {
        "greet": "Здравствуйте! Я ИИ-консультант магазина. В каталоге {total} товаров, в наличии — {in_stock}. "
                 "Могу найти товар, подсказать самый дешёвый или популярный, сравнить два товара и подобрать по вашим покупкам.",
        "help": "Я умею: искать товары («ноутбуки до 300 000 ₸»), показывать самые дешёвые/дорогие, популярные и "
                "лучшие по оценкам, сравнивать товары («сравни iPhone 15 и Galaxy S24») и советовать по вашей корзине и покупкам. "
                "Отвечаю только по реальным данным каталога.",
        "thanks": "Пожалуйста! Если нужно что-то ещё — спрашивайте.",
        "general": "Это вопрос не о товарах магазина — на такие я отвечаю, когда включена ИИ-модель. "
                   "А с покупками помогу прямо сейчас: что ищете?",
        "math": "{expr} = {result}",
        "whoami": "Я ИИ-консультант этого магазина: помогаю найти товар, сравнить цены и подобрать что-нибудь "
                  "по вашим покупкам. Что ищете?",
        "smalltalk": "У меня всё отлично, спасибо! Я консультант этого магазина: помогу найти товар, сравнить цены "
                     "или подобрать что-нибудь по вашим покупкам. Что ищете?",
        "not_understood": "Не нашёл в каталоге ничего по запросу «{words}». Я консультант магазина — спросите меня "
                          "о товарах, например: «смартфоны до 200 000 ₸», «самый популярный товар» или "
                          "«посоветуй ноутбук для учёбы».",
        "found": "Нашёл {n}{filters}. Вот подходящие:",
        "found_one": "Нашёл товар{filters}:",
        "none": "К сожалению, в каталоге нет товаров{filters}.",
        "similar": "Похожие на «{title}» и подходящие к нему товары:",
        "similar_many": "Похожие товары и то, что берут вместе с ними:",
        "no_more": "Это все подходящие товары{filters} — других вариантов в наличии нет.",
        "none_text": "По словам «{words}» ничего не нашлось, поэтому показываю всё{filters}:",
        "out_of_stock": "Такие товары есть{filters}, но сейчас их нет в наличии: {titles}.",
        "relax_price": "Ближайший вариант без ценового фильтра — «{title}» за {price}.",
        "price_max": "Самый дорогой товар{filters} — «{title}», {price}",
        "price_min": "Самый дешёвый товар{filters} — «{title}», {price}",
        "stock_yes": "в наличии {n} шт.",
        "stock_no": "сейчас нет в наличии",
        "in_stock_alt": "Из того, что есть в наличии: «{title}» за {price}.",
        "stock_list": "Наличие{filters}:",
        "stock_summary": "Сейчас в наличии {n}{filters}. Самые популярные из них:",
        "popular": "Самые популярные товары{filters} по числу продаж:",
        "popular_none": "Продаж{filters} пока не было, поэтому показываю товары с лучшими оценками:",
        "top_rated": "Лучшие по оценкам покупателей{filters} (учитываю и количество отзывов, не меньше {min}):",
        "top_rated_few": "Отзывов пока мало, вот товары с оценками{filters}:",
        "top_rated_none": "У товаров{filters} пока нет отзывов.",
        "recommend": "Рекомендую «{title}» — {price}{details}.",
        "recommend_also": "Также посмотрите другие варианты ниже.",
        "why_value": "Выбирал по соотношению цены и оценок покупателей.",
        "why_rating": "Выбирал по оценкам покупателей и продажам.",
        "why_personal": "Учёл ваши покупки и корзину.",
        "no_specs": "Подробных характеристик в базе нет — сужу по названию, цене, отзывам и продажам.",
        "purpose_study": "Для учёбы обычно не нужна самая дорогая модель — поэтому в приоритете выгодная цена при хороших отзывах.",
        "purpose_gaming": "Для игр смотрите на модели с пометкой «игровой»/RTX в названии.",
        "purpose_gift": "Для подарка выбрал то, что чаще покупают и выше оценивают.",
        "personal": "Подобрал по вашим покупкам и корзине:",
        "personal_new": "Вы ещё ничего не покупали, поэтому показываю то, что выбирают чаще всего:",
        "personal_guest": "Войдите в аккаунт, и я буду учитывать ваши покупки и корзину. Пока — популярные товары:",
        "cart": "К товарам в вашей корзине подойдут:",
        "cart_empty": "Ваша корзина пуста. Вот что может понравиться:",
        "cmp_need": "Назовите два товара для сравнения, например: «сравни iPhone 15 и Galaxy S24» "
                    "или «сравни первый и второй» после поиска.",
        "cmp_not_found": "Не нашёл в каталоге: «{words}». Уточните название.",
        "cmp_line": "• «{title}» — {price}; {rating}; продано {sold} шт.; {stock}; продавец {seller}.",
        "cmp_diff": "Разница в цене — {diff} («{cheap}» дешевле на {pct}%).",
        "cmp_same": "Цены одинаковые.",
        "cmp_pick_value": "Если важна цена — выгоднее «{title}».",
        "cmp_pick_rating": "По оценкам покупателей лучше «{title}».",
        "cmp_pick": "Мой выбор — «{title}»: {why}.",
        "cmp_why_rating": "у него выше оценки покупателей",
        "cmp_why_price": "оценки похожие, а цена ниже",
        "cmp_why_sales": "его чаще покупают",
        "cmp_other_cat": "Учтите: товары из разных категорий ({a} и {b}).",
        "rating": "рейтинг {r} ({n})",
        "no_rating": "отзывов нет",
        "unknown": "Не совсем понял вопрос. Попробуйте, например: «найди смартфоны до 200 000 ₸», "
                   "«самый популярный товар» или «посоветуй ноутбук для учёбы».",
        "need_login_cart": "Чтобы учитывать корзину, войдите в аккаунт.",
        "f_cat": " в категории «{v}»",
        "f_seller": " у продавца «{v}»",
        "f_text": " по запросу «{v}»",
        "f_range": " от {a} до {b}",
        "f_min": " от {a}",
        "f_max": " до {b}",
        "f_below": " дешевле {b}",
        "f_above": " дороже {a}",
        "and": " и ",
        "sug": {
            "default": ["Самые популярные товары", "Лучшие по отзывам", "Что посоветуешь для меня?"],
            "list": ["Сравни первый и второй", "А дешевле?", "Покажи ещё"],
            "compare": ["Покажи похожие", "Самые популярные товары", "Что посоветуешь для меня?"],
        },
    },
    "en": {
        "greet": "Hi! I'm the store's AI shopping assistant. The catalog has {total} products, {in_stock} in stock. "
                 "I can find products, show the cheapest or most popular ones, compare two items and suggest picks based on your purchases.",
        "help": "I can: search products (\"laptops under 300,000 KZT\"), show the cheapest/most expensive, most popular and "
                "best-rated items, compare products (\"compare iPhone 15 and Galaxy S24\") and recommend based on your cart and orders. "
                "I only use real catalog data.",
        "thanks": "You're welcome! Ask me anything else.",
        "general": "That's not a question about the store's products — I answer those when the AI model is on. "
                   "I can help with shopping right now: what are you looking for?",
        "math": "{expr} = {result}",
        "whoami": "I'm this store's AI shopping assistant: I help find products, compare prices and pick something "
                  "based on your purchases. What are you looking for?",
        "smalltalk": "I'm doing great, thanks! I'm this store's shopping assistant: I can find products, compare "
                     "prices or suggest something based on your purchases. What are you looking for?",
        "not_understood": "I couldn't find anything for \"{words}\". I'm the store's shopping assistant — ask me about "
                          "products, e.g. \"smartphones under 200,000 KZT\", \"most popular products\" or "
                          "\"recommend a laptop for studying\".",
        "found": "I found {n}{filters}. Here are the best matches:",
        "found_one": "I found this product{filters}:",
        "none": "Sorry, there are no products{filters} in the catalog.",
        "similar": "Similar to \"{title}\" and items that go with it:",
        "similar_many": "Similar products and items bought together with them:",
        "no_more": "That's everything{filters} — there are no other options in stock.",
        "none_text": "Nothing matched \"{words}\", so here is everything{filters}:",
        "out_of_stock": "Such products exist{filters}, but they are out of stock right now: {titles}.",
        "relax_price": "The closest option without the price limit is \"{title}\" for {price}.",
        "price_max": "The most expensive product{filters} is \"{title}\" at {price}",
        "price_min": "The cheapest product{filters} is \"{title}\" at {price}",
        "stock_yes": "{n} in stock",
        "stock_no": "out of stock",
        "in_stock_alt": "The cheapest one in stock: \"{title}\" for {price}.",
        "stock_list": "Availability{filters}:",
        "stock_summary": "{n} are in stock{filters}. The most popular of them:",
        "popular": "The most popular products{filters} by units sold:",
        "popular_none": "There are no sales{filters} yet, so here are the best-rated products:",
        "top_rated": "Best rated by customers{filters} (number of reviews is taken into account, at least {min}):",
        "top_rated_few": "There are few reviews so far; products with ratings{filters}:",
        "top_rated_none": "Products{filters} have no reviews yet.",
        "recommend": "I recommend \"{title}\" — {price}{details}.",
        "recommend_also": "See other options below.",
        "why_value": "Picked for the best balance of price and customer ratings.",
        "why_rating": "Picked by customer ratings and sales.",
        "why_personal": "Your purchases and cart were taken into account.",
        "no_specs": "Detailed specifications are not stored in the catalog, so I judge by name, price, reviews and sales.",
        "purpose_study": "For studying you rarely need the most expensive model, so good value with solid reviews comes first.",
        "purpose_gaming": "For gaming, look for models marked \"gaming\"/RTX in the name.",
        "purpose_gift": "For a gift I picked what customers buy and rate the most.",
        "personal": "Picked for you based on your purchases and cart:",
        "personal_new": "You haven't bought anything yet, so here is what customers choose most:",
        "personal_guest": "Sign in and I'll take your orders and cart into account. Meanwhile, popular products:",
        "cart": "These go well with the items in your cart:",
        "cart_empty": "Your cart is empty. You might like:",
        "cmp_need": "Name two products to compare, e.g. \"compare iPhone 15 and Galaxy S24\", "
                    "or say \"compare the first and second\" after a search.",
        "cmp_not_found": "I couldn't find \"{words}\" in the catalog. Please clarify the name.",
        "cmp_line": "• \"{title}\" — {price}; {rating}; {sold} sold; {stock}; seller {seller}.",
        "cmp_diff": "Price difference: {diff} (\"{cheap}\" is {pct}% cheaper).",
        "cmp_same": "The prices are the same.",
        "cmp_pick_value": "If price matters most, \"{title}\" is the better deal.",
        "cmp_pick_rating": "Customers rate \"{title}\" higher.",
        "cmp_pick": "My pick is \"{title}\": {why}.",
        "cmp_why_rating": "it has better customer ratings",
        "cmp_why_price": "ratings are similar and it costs less",
        "cmp_why_sales": "it sells better",
        "cmp_other_cat": "Note: these are from different categories ({a} and {b}).",
        "rating": "rating {r} ({n})",
        "no_rating": "no reviews",
        "unknown": "I didn't quite get that. Try: \"find smartphones under 200,000 KZT\", "
                   "\"most popular products\" or \"recommend a laptop for studying\".",
        "need_login_cart": "Sign in so I can use your cart.",
        "f_cat": " in \"{v}\"",
        "f_seller": " from \"{v}\"",
        "f_text": " for \"{v}\"",
        "f_range": " between {a} and {b}",
        "f_min": " from {a}",
        "f_max": " under {b}",
        "f_below": " cheaper than {b}",
        "f_above": " more expensive than {a}",
        "and": " and ",
        "sug": {
            "default": ["Most popular products", "Best rated products", "Recommend something for me"],
            "list": ["Compare the first and second", "Cheaper?", "Show more"],
            "compare": ["Show similar", "Most popular products", "Recommend something for me"],
        },
    },
    "kk": {
        "greet": "Сәлеметсіз бе! Мен дүкеннің ЖИ-кеңесшісімін. Каталогта {total} тауар бар, қоймада — {in_stock}. "
                 "Тауар іздеп, ең арзан не танымал тауарды көрсетіп, екі тауарды салыстырып, сатып алуларыңызға қарай ұсына аламын.",
        "help": "Мен: тауар іздеймін («300 000 ₸ дейін ноутбук»), ең арзан/қымбат, танымал және жоғары бағаланған тауарларды "
                "көрсетемін, тауарларды салыстырамын («iPhone 15 және Galaxy S24 салыстыр») және себет пен сатып алуларыңызға қарай ұсынамын. "
                "Тек каталогтағы нақты деректерді қолданамын.",
        "thanks": "Оқасы жоқ! Тағы сұрақ болса, жазыңыз.",
        "general": "Бұл дүкен тауарлары туралы сұрақ емес — мұндай сұрақтарға ЖИ-модель қосулы кезде жауап беремін. "
                   "Ал сатып алуға қазір көмектесемін: не іздеп жүрсіз?",
        "math": "{expr} = {result}",
        "whoami": "Мен осы дүкеннің ЖИ-кеңесшісімін: тауар табуға, бағаларды салыстыруға және сатып алуларыңызға "
                  "қарай таңдауға көмектесемін. Не іздеп жүрсіз?",
        "smalltalk": "Жақсы, рахмет! Мен осы дүкеннің кеңесшісімін: тауар тауып, бағаларды салыстырып, "
                     "сатып алуларыңызға қарай ұсына аламын. Не іздеп жүрсіз?",
        "not_understood": "Каталогтан «{words}» бойынша ештеңе табылмады. Мен дүкен кеңесшісімін — тауарлар туралы "
                          "сұраңыз, мысалы: «200 000 ₸ дейін смартфон», «ең танымал тауар» немесе «оқуға ноутбук ұсын».",
        "found": "{n} табылды{filters}. Ең сәйкестері:",
        "found_one": "Тауар табылды{filters}:",
        "none": "Өкінішке қарай, каталогта{filters} тауар жоқ.",
        "similar": "«{title}» тауарына ұқсас және бірге алынатын тауарлар:",
        "similar_many": "Ұқсас тауарлар және бірге алынатындар:",
        "no_more": "Бұл{filters} барлық сәйкес тауарлар — қоймада басқа нұсқа жоқ.",
        "none_text": "«{words}» бойынша ештеңе табылмады, сондықтан барлығын көрсетемін{filters}:",
        "out_of_stock": "Мұндай тауарлар бар{filters}, бірақ қазір қоймада жоқ: {titles}.",
        "relax_price": "Баға шектеуінсіз ең жақын нұсқа — «{title}», {price}.",
        "price_max": "Ең қымбат тауар{filters} — «{title}», {price}",
        "price_min": "Ең арзан тауар{filters} — «{title}», {price}",
        "stock_yes": "қоймада {n} дана",
        "stock_no": "қазір қоймада жоқ",
        "in_stock_alt": "Қоймада барларының ішінде: «{title}», {price}.",
        "stock_list": "Қоймадағы жағдай{filters}:",
        "stock_summary": "Қазір қоймада {n}{filters}. Ең танымалдары:",
        "popular": "Сатылым саны бойынша ең танымал тауарлар{filters}:",
        "popular_none": "Әзірге сатылым жоқ{filters}, сондықтан ең жоғары бағаланған тауарлар:",
        "top_rated": "Сатып алушылар ең жоғары бағалаған тауарлар{filters} (пікір саны ескеріледі, кемінде {min}):",
        "top_rated_few": "Пікірлер әзірге аз, бағасы бар тауарлар{filters}:",
        "top_rated_none": "Тауарлар{filters} бойынша әзірге пікір жоқ.",
        "recommend": "«{title}» ұсынамын — {price}{details}.",
        "recommend_also": "Басқа нұсқаларды төменнен қараңыз.",
        "why_value": "Баға мен сатып алушылар бағасының арақатынасы бойынша таңдадым.",
        "why_rating": "Сатып алушылардың бағасы мен сатылым бойынша таңдадым.",
        "why_personal": "Сатып алуларыңыз бен себетіңіз ескерілді.",
        "no_specs": "Каталогта толық сипаттамалар жоқ — атауы, бағасы, пікірлер мен сатылым бойынша бағалаймын.",
        "purpose_study": "Оқу үшін ең қымбат модель қажет емес — сондықтан жақсы пікірлі тиімді баға бірінші орында.",
        "purpose_gaming": "Ойындар үшін атауында «игровой»/RTX бар модельдерге қараңыз.",
        "purpose_gift": "Сыйлыққа жиі алатын және жоғары бағаланған тауарларды таңдадым.",
        "personal": "Сатып алуларыңыз бен себетіңізге қарай таңдадым:",
        "personal_new": "Сіз әлі ештеңе сатып алмадыңыз, сондықтан жиі таңдалатын тауарлар:",
        "personal_guest": "Аккаунтқа кіріңіз, сонда сатып алуларыңыз бен себетіңізді ескеремін. Әзірге — танымал тауарлар:",
        "cart": "Себеттегі тауарларға мыналар сай келеді:",
        "cart_empty": "Себетіңіз бос. Мыналар ұнауы мүмкін:",
        "cmp_need": "Салыстыру үшін екі тауарды атаңыз, мысалы: «iPhone 15 және Galaxy S24 салыстыр» "
                    "немесе іздеуден кейін «бірінші және екінші салыстыр».",
        "cmp_not_found": "Каталогтан табылмады: «{words}». Атауын нақтылаңыз.",
        "cmp_line": "• «{title}» — {price}; {rating}; {sold} дана сатылды; {stock}; сатушы {seller}.",
        "cmp_diff": "Баға айырмашылығы — {diff} («{cheap}» {pct}% арзан).",
        "cmp_same": "Бағалары бірдей.",
        "cmp_pick_value": "Баға маңызды болса — «{title}» тиімдірек.",
        "cmp_pick_rating": "Сатып алушылар «{title}» тауарын жоғары бағалайды.",
        "cmp_pick": "Менің таңдауым — «{title}»: {why}.",
        "cmp_why_rating": "сатып алушылар бағасы жоғары",
        "cmp_why_price": "бағалары ұқсас, ал құны төмен",
        "cmp_why_sales": "оны жиі сатып алады",
        "cmp_other_cat": "Ескеріңіз: тауарлар әртүрлі санаттан ({a} және {b}).",
        "rating": "рейтинг {r} ({n} пікір)",
        "no_rating": "пікір жоқ",
        "unknown": "Сұрақты толық түсінбедім. Мысалы: «200 000 ₸ дейін смартфон тап», «ең танымал тауар» "
                   "немесе «оқуға ноутбук ұсын».",
        "need_login_cart": "Себетті ескеру үшін аккаунтқа кіріңіз.",
        "f_cat": " «{v}» санатында",
        "f_seller": " «{v}» сатушысында",
        "f_text": " «{v}» бойынша",
        "f_range": " {a} – {b} аралығында",
        "f_min": " {a} бастап",
        "f_max": " {b} дейін",
        "f_below": " {b} арзанырақ",
        "f_above": " {a} қымбатырақ",
        "and": " және ",
        "sug": {
            "default": ["Ең танымал тауарлар", "Ең жоғары бағаланған", "Маған не ұсынасың?"],
            "list": ["Бірінші және екінші салыстыр", "Арзанырақ бар ма?", "Тағы көрсет"],
            "compare": ["Ұқсастарын көрсет", "Ең танымал тауарлар", "Маған не ұсынасың?"],
        },
    },
}


def _plural_ru(n, one, few, many):
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def count_products(n, lang):
    if lang == "ru":
        return f"{n} {_plural_ru(n, 'товар', 'товара', 'товаров')}"
    if lang == "kk":
        return f"{n} тауар"
    return f"{n} product" + ("" if n == 1 else "s")


def count_reviews(n, lang):
    if lang == "ru":
        return f"{n} {_plural_ru(n, 'отзыв', 'отзыва', 'отзывов')}"
    if lang == "kk":
        return f"{n}"
    return f"{n} review" + ("" if n == 1 else "s")


def tg(value):
    return f"{money(value)} ₸"


@dataclass
class Answer:
    lang: str
    intent: str
    text: str
    products: list = field(default_factory=list)
    facts: list = field(default_factory=list)
    suggestions: list = field(default_factory=list)
    ctx: dict = field(default_factory=dict)
    use_llm: bool = True


@dataclass
class Filters:
    category_ids: list = None
    category_names: list = field(default_factory=list)
    seller_ids: list = None
    seller_names: list = field(default_factory=list)
    words: list = field(default_factory=list)
    price_min: float = None
    price_max: float = None
    below: float = None
    above: float = None

    def query(self, with_words=True):
        return {
            "category_ids": self.category_ids,
            "seller_ids": self.seller_ids,
            "price_min": self.price_min,
            "price_max": self.price_max,
            "patterns": expand_patterns(self.words) if with_words else (),
        }

    def describe(self, lang, with_words=True, with_price=True):
        L = T[lang]
        parts = []
        if self.category_names:
            parts.append(L["f_cat"].format(v=", ".join(self.category_names)))
        if self.seller_names:
            parts.append(L["f_seller"].format(v=", ".join(self.seller_names)))
        if with_words and self.words:
            parts.append(L["f_text"].format(v=" ".join(self.words)))
        if with_price and self.below is not None:
            parts.append(L["f_below"].format(b=tg(self.below)))
        elif with_price and self.above is not None:
            parts.append(L["f_above"].format(a=tg(self.above)))
        elif with_price:
            if self.price_min is not None and self.price_max is not None:
                parts.append(L["f_range"].format(a=tg(self.price_min), b=tg(self.price_max)))
            elif self.price_min is not None:
                parts.append(L["f_min"].format(a=tg(self.price_min)))
            elif self.price_max is not None:
                parts.append(L["f_max"].format(b=tg(self.price_max)))
        return "".join(parts)

    def to_ctx(self):
        return {
            "c": self.category_ids, "cn": self.category_names, "s": self.seller_ids, "sn": self.seller_names,
            "w": self.words, "pmin": self.price_min, "pmax": self.price_max,
            "lo": self.below, "hi": self.above,
        }

    @classmethod
    def from_ctx(cls, ctx):
        return cls(
            category_ids=ctx.get("c"), category_names=ctx.get("cn") or [], seller_ids=ctx.get("s"),
            seller_names=ctx.get("sn") or [], words=ctx.get("w") or [],
            price_min=ctx.get("pmin"), price_max=ctx.get("pmax"), below=ctx.get("lo"), above=ctx.get("hi"),
        )

    @property
    def empty(self):
        return not (self.category_ids or self.seller_ids or self.words
                    or self.price_min is not None or self.price_max is not None)


def _expand(word):
    out = [word]
    for key, values in SYNONYMS.items():
        if word == key or (len(key) >= 4 and word.startswith(key)):
            out.extend(values)
    return list(dict.fromkeys(out))


def expand_patterns(words):
    return data.text_patterns([w for word in words for w in _expand(word)])


def _stem_match(a, b):
    a, b = nlu.stem(a), nlu.stem(b)
    if min(len(a), len(b)) < 4:
        return a == b
    return a.startswith(b) or b.startswith(a)


def match_categories(categories, words):
    hits, used = [], set()
    for word in words:
        if word.isdigit():
            continue
        variants = _expand(word)
        for cat in categories:
            name_tokens = nlu.tokenize(cat["name"])
            if any(_stem_match(v, nt) for v in variants for nt in name_tokens):
                if cat not in hits:
                    hits.append(cat)
                used.add(word)
    if not hits:
        return None, [], used
    hits = [c for c in hits if not any(o["parent_id"] == c["id"] for o in hits)] or hits
    return data.with_descendants(categories, [c["id"] for c in hits]), [c["name"] for c in hits], used


def match_sellers(sellers, words, wants_seller):
    hits, used = [], set()
    for word in words:
        if len(word) < 3 or word.isdigit():
            continue
        for seller in sellers:
            name_tokens = [t for t in nlu.tokenize(seller["name"]) if len(t) >= 3]
            exact = word in name_tokens
            if exact or (wants_seller and any(_stem_match(word, nt) for nt in name_tokens)):
                if seller not in hits:
                    hits.append(seller)
                used.add(word)
    if not hits:
        return None, [], used
    return [s["id"] for s in hits], [s["name"] for s in hits], used


def resolve_filters(cur, parsed):
    categories = data.load_categories(cur)
    sellers = data.load_sellers(cur)
    cat_ids, cat_names, used_c = match_categories(categories, parsed.content)
    seller_ids, seller_names, used_s = match_sellers(sellers, parsed.content, parsed.wants_seller)
    rest = [w for w in parsed.content if w not in used_c and w not in used_s]
    return Filters(
        category_ids=cat_ids, category_names=cat_names, seller_ids=seller_ids, seller_names=seller_names,
        words=rest, price_min=parsed.price_min, price_max=parsed.price_max,
    )


def _best_matches(rows):
    if not rows:
        return rows
    top = max(r["match"] for r in rows)
    return [r for r in rows if r["match"] == top] if top >= 2 else rows


def search(cur, flt, order="relevance", in_stock=True, limit=SEARCH_POOL, exclude=None):
    rows, total = data.find_products(cur, order=order, in_stock=in_stock, limit=limit,
                                     exclude_ids=exclude, **flt.query())
    if flt.words and rows:
        rows = _best_matches(rows)
        total = len(rows) if len(rows) < limit else total
    if not rows and flt.words and (flt.category_ids or flt.seller_ids):
        rows, total = data.find_products(cur, order=order, in_stock=in_stock, limit=limit,
                                         exclude_ids=exclude, **flt.query(with_words=False))
        return rows, total, True
    return rows, total, False


def rating_text(item, lang):
    if item["rating"] is None:
        return T[lang]["no_rating"]
    return T[lang]["rating"].format(r=item["rating"], n=count_reviews(item["reviews"], lang))


def stock_text(item, lang):
    return T[lang]["stock_yes"].format(n=item["stock_qty"]) if item["stock_qty"] > 0 else T[lang]["stock_no"]


def fact(item, lang):
    return (f"«{item['title']}»: {tg(item['price'])}; {rating_text(item, lang)}; "
            f"sold={item['sold']}; {stock_text(item, lang)}; category={item['category']}; seller={item['seller']}")


def _cards(items, reason=None):
    return [dict(item, reason=reason(item) if reason else item.get("reason")) for item in items[:CARD_LIMIT]]


def _sold_label(item, lang):
    return {"ru": f"Продано: {item['sold']} шт.", "en": f"Sold: {item['sold']}",
            "kk": f"Сатылды: {item['sold']} дана"}[lang]


def _rating_label(item, lang):
    return f"★ {item['rating']} · {count_reviews(item['reviews'], lang)}" if item["rating"] is not None else None


def _list_answer(lang, intent, head, items, flt, reason=None, extra=()):
    if not items:
        return Answer(lang=lang, intent=intent, text=T[lang]["none"].format(filters=flt.describe(lang)),
                      suggestions=T[lang]["sug"]["default"], ctx={"f": flt.to_ctx(), "ids": []}, use_llm=False)
    text = " ".join([head, *extra]).strip()
    return Answer(
        lang=lang, intent=intent, text=text, products=_cards(items, reason),
        facts=[fact(i, lang) for i in items[:CARD_LIMIT]],
        suggestions=T[lang]["sug"]["list"] if len(items) > 1 else T[lang]["sug"]["default"],
        ctx={"f": flt.to_ctx(), "ids": [i["id"] for i in items[:CARD_LIMIT]]},
    )


def do_search(cur, p, flt, lang, order="relevance", exclude=None):
    L = T[lang]
    rows, total, dropped = search(cur, flt, order=order, exclude=exclude)
    if rows:
        if dropped:
            head = L["none_text"].format(words=" ".join(flt.words), filters=flt.describe(lang, with_words=False))
            flt = Filters(**{**flt.__dict__, "words": []})
        elif total == 1:
            head = L["found_one"].format(filters=flt.describe(lang))
        else:
            head = L["found"].format(n=count_products(total, lang), filters=flt.describe(lang))
        return _list_answer(lang, "search", head, rows, flt)

    if exclude:
        return Answer(lang=lang, intent="search", text=L["no_more"].format(filters=flt.describe(lang)),
                      suggestions=L["sug"]["default"], ctx={"f": flt.to_ctx(), "ids": list(exclude)}, use_llm=False)

    gone, _, _ = search(cur, flt, order=order, in_stock=False, limit=5)
    if gone:
        text = L["out_of_stock"].format(filters=flt.describe(lang), titles=", ".join(f"«{g['title']}»" for g in gone[:3]))
        return Answer(lang=lang, intent="search", text=text, facts=[fact(g, lang) for g in gone[:3]],
                      suggestions=L["sug"]["default"], ctx={"f": flt.to_ctx(), "ids": []})

    text = L["none"].format(filters=flt.describe(lang))
    extra = []
    if flt.price_min is not None or flt.price_max is not None:
        relaxed = Filters(**{**flt.__dict__, "price_min": None, "price_max": None})
        near_order = "price_asc" if flt.price_max is not None else "price_desc"
        near, _, _ = search(cur, relaxed, order=near_order, limit=1)
        if near:
            extra.append(L["relax_price"].format(title=near[0]["title"], price=tg(near[0]["price"])))
            return Answer(lang=lang, intent="search", text=" ".join([text, *extra]), products=_cards(near),
                          facts=[fact(near[0], lang)], suggestions=L["sug"]["default"],
                          ctx={"f": relaxed.to_ctx(), "ids": [near[0]["id"]]})
    return Answer(lang=lang, intent="search", text=text, suggestions=L["sug"]["default"],
                  ctx={"f": flt.to_ctx(), "ids": []})


def do_extreme(cur, p, flt, lang, most_expensive):
    L = T[lang]
    order = "price_desc" if most_expensive else "price_asc"
    rows, _, _ = search(cur, flt, order=order, in_stock=False, limit=3)
    if not rows:
        return do_search(cur, p, flt, lang)
    top = rows[0]
    key = "price_max" if most_expensive else "price_min"
    parts = [L[key].format(filters=flt.describe(lang), title=top["title"], price=tg(top["price"]))
             + f" ({stock_text(top, lang)}; {rating_text(top, lang)}; {top['seller']})."]
    shown = [top]
    if top["stock_qty"] <= 0:
        alt, _, _ = search(cur, flt, order=order, in_stock=True, limit=1)
        if alt:
            parts.append(L["in_stock_alt"].format(title=alt[0]["title"], price=tg(alt[0]["price"])))
            shown.append(alt[0])
    others, _, _ = search(cur, flt, order=order, in_stock=True, limit=CARD_LIMIT)
    shown += [o for o in others if o["id"] not in {s["id"] for s in shown}]
    return _list_answer(lang, key, " ".join(parts), shown, flt)


def do_in_stock(cur, p, flt, lang):
    L = T[lang]
    if flt.words or flt.category_ids or flt.seller_ids:
        rows, _, dropped = search(cur, flt, in_stock=False, limit=CARD_LIMIT)
        if rows and not dropped and flt.words:
            lines = [f"• «{r['title']}» — {tg(r['price'])}, {stock_text(r, lang)}" for r in rows[:4]]
            head = L["stock_list"].format(filters=flt.describe(lang)) + "\n" + "\n".join(lines)
            available = [r for r in rows if r["stock_qty"] > 0]
            ans = _list_answer(lang, "in_stock", head, available or rows, flt)
            ans.facts = [fact(r, lang) for r in rows[:4]]
            return ans
    rows, total, _ = search(cur, flt, order="popular", limit=CARD_LIMIT)
    if not rows:
        return do_search(cur, p, flt, lang)
    head = L["stock_summary"].format(n=count_products(total, lang), filters=flt.describe(lang))
    return _list_answer(lang, "in_stock", head, rows, flt, reason=lambda i: _sold_label(i, lang))


def do_popular(cur, p, flt, lang):
    L = T[lang]
    rows, _, _ = search(cur, flt, order="popular", limit=CARD_LIMIT)
    rows_sold = [r for r in rows if r["sold"] > 0]
    if rows_sold:
        return _list_answer(lang, "popular", L["popular"].format(filters=flt.describe(lang)), rows_sold, flt,
                            reason=lambda i: _sold_label(i, lang))
    if rows:
        return _list_answer(lang, "popular", L["popular_none"].format(filters=flt.describe(lang)),
                            sorted(rows, key=lambda r: -r["rating_score"]), flt,
                            reason=lambda i: _rating_label(i, lang))
    return do_search(cur, p, flt, lang)


def do_top_rated(cur, p, flt, lang):
    L = T[lang]
    q = flt.query()
    rows, _ = data.find_products(cur, order="rating", min_reviews=data.MIN_REVIEWS_FOR_TOP, limit=CARD_LIMIT, **q)
    if rows:
        head = L["top_rated"].format(filters=flt.describe(lang), min=data.MIN_REVIEWS_FOR_TOP)
        return _list_answer(lang, "top_rated", head, rows, flt, reason=lambda i: _rating_label(i, lang))
    rows, _ = data.find_products(cur, order="rating", min_reviews=1, limit=CARD_LIMIT, **q)
    if rows:
        return _list_answer(lang, "top_rated", L["top_rated_few"].format(filters=flt.describe(lang)), rows, flt,
                            reason=lambda i: _rating_label(i, lang))
    any_rows, _, _ = search(cur, flt, limit=1)
    if any_rows:
        return Answer(lang=lang, intent="top_rated", text=L["top_rated_none"].format(filters=flt.describe(lang)),
                      suggestions=L["sug"]["default"], ctx={"f": flt.to_ctx(), "ids": []})
    return do_search(cur, p, flt, lang)


def _personal_signals(cur, user):
    if not user:
        return {}, {}
    cart = data.user_cart_ids(cur, user["id"])
    seeds = list(dict.fromkeys([*cart, *rec.recent_purchase_ids(cur, user["id"])]))
    personal = rec.hybrid_scores(cur, seeds, user["id"]) if seeds else {}
    return personal, rec.category_affinity(cur, user["id"], cart)


def do_recommend(cur, p, flt, lang, user):
    L = T[lang]
    if flt.empty and not p.purpose:
        return do_personal(cur, p, flt, lang, user)

    rows, _, dropped = search(cur, flt, order="rating", limit=SEARCH_POOL)
    if not rows:
        return do_search(cur, p, flt, lang)
    if dropped:
        flt = Filters(**{**flt.__dict__, "words": []})
    if p.purpose == "gaming":
        gaming, _ = data.find_products(cur, limit=SEARCH_POOL, **{**flt.query(with_words=False),
                                                                     "patterns": data.text_patterns(GAMING_PATTERNS)})
        rows = gaming or rows

    personal, affinity = _personal_signals(cur, user)
    prefer = "value" if p.prefer == "value" else None
    ranked = rec.rank_candidates(rows, affinity=affinity, prefer=prefer, personal=personal)
    top = ranked[0]

    details = []
    if top["rating"] is not None:
        details.append(rating_text(top, lang))
    if top["sold"]:
        details.append(_sold_label(top, lang).lower())
    details.append(stock_text(top, lang))
    details = ", ".join(details).rstrip(".")
    text = [L["recommend"].format(title=top["title"], price=tg(top["price"]), details=", " + details)]
    if p.purpose in ("study", "gaming", "gift"):
        text.append(L[f"purpose_{p.purpose}"])
    elif prefer == "value":
        text.append(L["why_value"])
    elif personal or affinity:
        text.append(L["why_personal"])
    else:
        text.append(L["why_rating"])
    text.append(L["no_specs"])
    labels = rec.REASONS[lang]
    return _list_answer(lang, "recommend", " ".join(text), ranked, flt,
                        reason=lambda i: labels.get(i.get("reason_code"), None))


def do_personal(cur, p, flt, lang, user, from_cart=False):
    L = T[lang]
    labels = rec.REASONS[lang]
    if not user:
        items = rec.recommend(cur, [], limit=CARD_LIMIT, lang=lang)
        return _list_answer(lang, "personal", L["personal_guest"], items, flt)
    cart = data.user_cart_ids(cur, user["id"])
    if from_cart:
        if not cart:
            items = rec.get_user_recommendations(cur, user["id"], limit=CARD_LIMIT, lang=lang)
            return _list_answer(lang, "cart", L["cart_empty"], items, flt)
        items = rec.recommend(cur, cart, limit=CARD_LIMIT, user_id=user["id"], exclude=cart, lang=lang)
        return _list_answer(lang, "cart", L["cart"], items, flt)
    has_history = bool(cart or rec.recent_purchase_ids(cur, user["id"]))
    items = rec.get_user_recommendations(cur, user["id"], cart, limit=CARD_LIMIT, lang=lang)
    head = L["personal"] if has_history else L["personal_new"]
    return _list_answer(lang, "personal", head, items, flt, reason=lambda i: labels.get(i.get("reason_code")))


def _find_one(cur, words):
    patterns = expand_patterns(words)
    if not patterns:
        return None
    rows, _ = data.find_products(cur, patterns=patterns, in_stock=False, limit=10)
    if not rows:
        return None
    best = max(r["match"] for r in rows)
    rows = [r for r in rows if r["match"] == best]
    return sorted(rows, key=lambda r: (-(r["stock_qty"] > 0), -r["rating_score"], -r["sold"]))[0]


def do_compare(cur, p, lang, ctx):
    L = T[lang]
    last_ids = (ctx or {}).get("ids") or []
    items, missing = [], []
    if p.ordinals and last_ids:
        picks = [last_ids[i - 1] for i in p.ordinals if 0 < i <= len(last_ids)]
        items = data.products_by_ids(cur, picks)
    elif len(p.compare_parts) >= 2:
        for words in p.compare_parts[:3]:
            found = _find_one(cur, words)
            if found and found["id"] not in {i["id"] for i in items}:
                items.append(found)
            elif not found:
                missing.append(" ".join(words))
    elif len(last_ids) >= 2:
        items = data.products_by_ids(cur, last_ids[:2])

    if len(items) < 2:
        text = L["cmp_not_found"].format(words=", ".join(missing)) if missing else L["cmp_need"]
        return Answer(lang=lang, intent="compare", text=text, products=_cards(items),
                      facts=[fact(i, lang) for i in items], suggestions=L["sug"]["default"],
                      ctx={"ids": [i["id"] for i in items]}, use_llm=False)

    a, b = items[0], items[1]
    lines = [L["cmp_line"].format(title=i["title"], price=tg(i["price"]), rating=rating_text(i, lang),
                                  sold=i["sold"], stock=stock_text(i, lang), seller=i["seller"]) for i in (a, b)]
    if a["price"] == b["price"]:
        lines.append(L["cmp_same"])
    else:
        cheap, dear = (a, b) if a["price"] < b["price"] else (b, a)
        diff = dear["price"] - cheap["price"]
        pct = round(float(diff) / float(dear["price"]) * 100)
        lines.append(L["cmp_diff"].format(diff=tg(diff), cheap=cheap["title"], pct=pct))
    if a["category_id"] != b["category_id"]:
        lines.append(L["cmp_other_cat"].format(a=a["category"], b=b["category"]))

    cheap = a if a["price"] <= b["price"] else b
    better_rated = a if a["rating_score"] >= b["rating_score"] else b
    if p.prefer == "value":
        lines.append(L["cmp_pick_value"].format(title=cheap["title"]))
    elif p.prefer == "quality" and a["rating_score"] != b["rating_score"]:
        lines.append(L["cmp_pick_rating"].format(title=better_rated["title"]))
    else:
        gap = abs(a["rating_score"] - b["rating_score"])
        if gap >= 0.2:
            pick, why = better_rated, L["cmp_why_rating"]
        elif a["price"] != b["price"]:
            pick, why = cheap, L["cmp_why_price"]
        else:
            pick = a if a["sold"] >= b["sold"] else b
            why = L["cmp_why_sales"]
        lines.append(L["cmp_pick"].format(title=pick["title"], why=why))
    lines.append(L["no_specs"])

    return Answer(
        lang=lang, intent="compare", text="\n".join(lines), products=_cards([a, b]),
        facts=[fact(a, lang), fact(b, lang)], suggestions=L["sug"]["compare"],
        ctx={"ids": [a["id"], b["id"]], "f": Filters(category_ids=[a["category_id"]],
                                                       category_names=[a["category"]]).to_ctx()},
    )


def do_followup(cur, p, lang, ctx):
    flt = Filters.from_ctx(ctx.get("f") or {})
    shown = data.products_by_ids(cur, ctx.get("ids") or [])
    if p.followup == "similar" and shown:
        items = rec.recommend(cur, [i["id"] for i in shown[:2]], limit=CARD_LIMIT, lang=lang)
        head = T[lang]["similar"].format(title=shown[0]["title"]) if len(shown) == 1 else T[lang]["similar_many"]
        return _list_answer(lang, "recommend", head, items, flt)
    if p.followup == "more":
        return do_search(cur, p, flt, lang, exclude=ctx.get("ids") or None)
    if not shown:
        return None
    if p.followup == "cheaper":
        flt.below = float(min(i["price"] for i in shown))
        flt.price_max, flt.price_min, flt.above = flt.below - 0.01, None, None
        return do_search(cur, p, flt, lang, order="price_desc")
    flt.above = float(max(i["price"] for i in shown))
    flt.price_min, flt.price_max, flt.below = flt.above + 0.01, None, None
    return do_search(cur, p, flt, lang, order="price_asc")


def do_greeting(cur, lang, key):
    ov = data.catalog_overview(cur)
    text = T[lang][key].format(total=ov["total"], in_stock=ov["in_stock"])
    return Answer(lang=lang, intent=key, text=text, suggestions=T[lang]["sug"]["default"], use_llm=False)


def answer(cur, message, user=None, ctx=None, parsed=None):
    p = parsed or nlu.parse(message)
    lang = p.lang
    ctx = ctx or {}
    flt = resolve_filters(cur, p)
    intent = p.intent

    if p.followup and ctx and flt.empty and intent in ("unknown", "search", "price_min", "price_max", "recommend"):
        result = do_followup(cur, p, lang, ctx)
        if result:
            return result

    if intent == "compare":
        return do_compare(cur, p, lang, ctx)
    if intent == "price_max":
        return do_extreme(cur, p, flt, lang, most_expensive=True)
    if intent == "price_min":
        return do_extreme(cur, p, flt, lang, most_expensive=False)
    if intent == "in_stock":
        return do_in_stock(cur, p, flt, lang)
    if intent == "popular":
        return do_popular(cur, p, flt, lang)
    if intent == "top_rated":
        return do_top_rated(cur, p, flt, lang)
    if intent == "recommend":
        return do_recommend(cur, p, flt, lang, user)
    if intent == "personal":
        return do_personal(cur, p, flt, lang, user)
    if intent == "cart":
        return do_personal(cur, p, flt, lang, user, from_cart=True)
    if intent == "math":
        result = safe_calc(nlu.math_expression(message) or "")
        if result is not None:
            expr = nlu.math_expression(message)
            return Answer(lang=lang, intent="math", text=T[lang]["math"].format(expr=expr, result=result),
                          suggestions=T[lang]["sug"]["default"], use_llm=False)
        intent = "general"
    if intent == "general":
        return Answer(lang=lang, intent="general", text=T[lang]["general"], suggestions=T[lang]["sug"]["default"])
    if intent == "smalltalk":
        who = {"кто", "who", "кімсің", "кім", "бот", "bot", "робот", "зовут", "name", "атың", "человек", "human"}
        key = "whoami" if who & set(p.tokens) else "smalltalk"
        return Answer(lang=lang, intent="smalltalk", text=T[lang][key], suggestions=T[lang]["sug"]["default"])
    if intent in ("greeting", "help", "thanks"):
        if intent == "thanks":
            return Answer(lang=lang, intent="thanks", text=T[lang]["thanks"], suggestions=T[lang]["sug"]["default"],
                          use_llm=False)
        return do_greeting(cur, lang, "greet" if intent == "greeting" else "help")
    if intent == "search" or not flt.empty:
        order = "price_asc" if p.prefer == "value" else "relevance"
        result = do_search(cur, p, flt, lang, order=order)
        guessed_search = not p.all_intents and p.source == "rules"
        no_price = p.price_min is None and p.price_max is None
        if guessed_search and no_price and not result.products and not result.facts and p.content:
            return Answer(lang=lang, intent="unknown", suggestions=T[lang]["sug"]["default"], use_llm=False,
                          text=T[lang]["not_understood"].format(words=" ".join(p.content)))
        return result
    return Answer(lang=lang, intent="unknown", text=T[lang]["unknown"], suggestions=T[lang]["sug"]["default"],
                  use_llm=False)


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}


def safe_calc(expr):
    expr = expr.replace("×", "*").replace("x", "*").replace("÷", "/").replace(":", "/").replace("^", "**")
    expr = re.sub(r"(?<=\d),(?=\d)", ".", expr).replace(" ", "")

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Pow) and (abs(right) > 100 or abs(left) > 1e6):
                raise ValueError
            return _OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](walk(node.operand))
        raise ValueError

    try:
        value = walk(ast.parse(expr, mode="eval"))
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError, TypeError):
        return None
    if isinstance(value, float):
        value = round(value, 10)
        if value.is_integer():
            value = int(value)
    return value


LLM_INTENTS = [i for i in nlu.INTENTS if i not in ("unknown", "math")]
LLM_PURPOSES = ("study", "work", "gaming", "gift")

UNDERSTAND_PROMPT = (
    "You analyze messages sent to the shopping assistant of an online store in Kazakhstan. "
    "The customer may write in Russian, English or Kazakh. "
    "Return ONLY one JSON object, without any other text, with these keys:\n"
    '"intent": one of ' + ", ".join(LLM_INTENTS) + ";\n"
    '"query": list of words that name the wanted product, category, brand or model (as the customer wrote them, '
    "no prices, no verbs); empty list if none;\n"
    '"seller": store/seller name or null;\n'
    '"price_min": number in tenge or null; "price_max": number in tenge or null;\n'
    '"compare": list of product names to compare (only for intent compare), otherwise empty list;\n'
    '"purpose": one of study, work, gaming, gift or null;\n'
    '"budget": true if the customer wants something cheap or good value, otherwise false.\n'
    "Intent meaning: search = find/show products; price_max = the most expensive; price_min = the cheapest; "
    "in_stock = availability; recommend = advise which product to choose; popular = best-selling; "
    "top_rated = best ratings or reviews; compare = compare products; personal = suggestions based on my "
    "purchases; cart = suggestions for my cart; greeting; help = what can you do; thanks; "
    "smalltalk = chit-chat (how are you, who are you); "
    "general = any other question NOT about the store's products (school questions, facts, advice, jokes)."
)

UNDERSTAND_EXAMPLES = [
    ("Покажи ноутбуки до 300 тысяч",
     '{"intent": "search", "query": ["ноутбуки"], "seller": null, "price_min": null, "price_max": 300000, '
     '"compare": [], "purpose": null, "budget": false}'),
    ("which phone is better, iPhone 15 or Galaxy S24?",
     '{"intent": "compare", "query": ["phone"], "seller": null, "price_min": null, "price_max": null, '
     '"compare": ["iPhone 15", "Galaxy S24"], "purpose": null, "budget": false}'),
    ("Оқуға арзан ноутбук ұсыныңыз",
     '{"intent": "recommend", "query": ["ноутбук"], "seller": null, "price_min": null, "price_max": null, '
     '"compare": [], "purpose": "study", "budget": true}'),
    ("что сейчас в тренде у Технодома?",
     '{"intent": "popular", "query": [], "seller": "Технодом", "price_min": null, "price_max": null, '
     '"compare": [], "purpose": null, "budget": false}'),
]


def _parse_json(text):
    if not text:
        return None
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        return None
    raw = match.group(0)
    try:
        data = json.loads(raw)
    except ValueError:
        try:
            data = json.loads(re.sub(r"'", '"', raw))
        except ValueError:
            return None
    return data if isinstance(data, dict) else None


def _clean_words(values, limit=8):
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return []
    words = []
    for value in values[:limit]:
        if isinstance(value, str) and len(value) <= 60:
            words += [t for t in nlu.tokenize(value) if t not in nlu.STOP]
    return list(dict.fromkeys(words))


def _clean_price(value):
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(str(value).replace(" ", "").replace(",", "."))
    except ValueError:
        return None
    return number if 0 < number < 1_000_000_000 else None


SYSTEM_PROMPT = {
    "ru": "Ты — вежливый консультант интернет-магазина. Отвечай ТОЛЬКО на русском языке.",
    "en": "You are a polite online-store shopping consultant. Answer ONLY in English.",
    "kk": "Сен — интернет-дүкеннің сыпайы кеңесшісісің. ТЕК қазақ тілінде жауап бер.",
}
RULES = (
    "You answer the customer using ONLY the data from the store database given below. "
    "Never invent products, prices, ratings, stock, sales or specifications; if something is not in the data, "
    "say that this information is not available. Copy product names and numbers exactly. "
    "Answer the customer's question directly, explain the choice briefly, 2-4 short sentences. "
    "Do not list more than 3 products — product cards are shown separately. No markdown."
)

_NUM_RE = re.compile(r"\d+(?:[.,]\d+)?")


def _numbers(text):
    text = re.sub(r"(?<=\d)[ \u00a0\u202f](?=\d{3}\b)", "", text)
    return {n.replace(",", ".").rstrip("0").rstrip(".") if "." in n.replace(",", ".") else n
            for n in _NUM_RE.findall(text)}


def is_grounded(reply, allowed_text, lang):
    if not reply or len(reply) > 900:
        return False
    extra = _numbers(reply) - _numbers(allowed_text) - {str(i) for i in range(1, CARD_LIMIT + 1)}
    if extra:
        log.info("AI: ответ модели отброшен — числа не из базы: %s", sorted(extra))
        return False
    has_cyr = bool(re.search(r"[а-яё]", reply.lower()))
    if lang in ("ru", "kk") and not has_cyr:
        return False
    if re.search(r"select\s|insert\s|```", reply.lower()):
        return False
    return True


def polish(ans, message, langs):
    """Ответы формируются шаблонами; нейросеть (облако/llama.cpp) работает через app/agent.py."""
    return ans.text, False
