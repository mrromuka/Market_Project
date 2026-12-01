(function () {
    "use strict";

    var root = document.getElementById("aichat");
    if (!root) return;

    var toggle = document.getElementById("aichat-toggle");
    var panel = document.getElementById("aichat-panel");
    var log = document.getElementById("aichat-log");
    var form = document.getElementById("aichat-form");
    var input = document.getElementById("aichat-input");
    var sendBtn = document.getElementById("aichat-send");
    var closeBtn = document.getElementById("aichat-close");
    var clearBtn = document.getElementById("aichat-clear");

    var csrfMeta = document.querySelector('meta[name="csrf-token"]');
    var csrf = csrfMeta ? csrfMeta.getAttribute("content") : "";
    var endpoint = root.dataset.endpoint;
    var resetUrl = root.dataset.reset;
    var canBuy = root.dataset.canBuy === "1";

    var STORE_KEY = "aichat:v1:" + (root.dataset.user || "guest");
    var OPEN_KEY = "aichat:open";
    var MAX_STORED = 40;

    var history = [];
    var busy = false;

    var LABELS = {
        ru: { inStock: "В наличии", outStock: "Нет в наличии", more: "Подробнее", buy: "В корзину", retry: "Повторить" },
        en: { inStock: "In stock", outStock: "Out of stock", more: "Details", buy: "Add to cart", retry: "Retry" },
        kk: { inStock: "Қоймада бар", outStock: "Қоймада жоқ", more: "Толығырақ", buy: "Себетке", retry: "Қайталау" }
    };

    function labelsFor(lang) {
        return LABELS[lang] || LABELS.ru;
    }

    var WELCOME = {
        text: "Здравствуйте! Я помогу выбрать товар. Спросите, например:",
        suggestions: [
            "Найди смартфоны до 200 000 ₸",
            "Самые популярные товары",
            "Посоветуй ноутбук для учёбы",
            "Что посоветуешь по моим покупкам?"
        ]
    };

    function load(key, fallback) {
        try {
            var raw = window.sessionStorage.getItem(key);
            return raw ? JSON.parse(raw) : fallback;
        } catch (e) {
            return fallback;
        }
    }

    function save(key, value) {
        try {
            window.sessionStorage.setItem(key, JSON.stringify(value));
        } catch (e) { }
    }

    function el(tag, className, text) {
        var node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined && text !== null) node.textContent = text;
        return node;
    }

    function scrollDown() {
        log.scrollTop = log.scrollHeight;
    }

    function productCard(p, L) {
        var card = el("article", "aichat-card" + (p.in_stock ? "" : " aichat-card-out"));

        var img = el("a", "aichat-card-img");
        img.innerHTML = '<svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 7h12l1 13H5L6 7z"/><path d="M9 7V6a3 3 0 0 1 6 0v1"/></svg>';
        img.href = p.url;
        img.setAttribute("aria-hidden", "true");
        img.tabIndex = -1;
        card.appendChild(img);

        var body = el("div", "aichat-card-body");
        var title = el("a", "aichat-card-title", p.title);
        title.href = p.url;
        body.appendChild(title);

        var meta = el("div", "aichat-card-meta");
        meta.appendChild(el("span", "aichat-card-price", p.price));
        if (p.rating !== null && p.rating !== undefined) {
            meta.appendChild(el("span", "aichat-card-rating", "★ " + p.rating + " (" + p.reviews + ")"));
        }
        body.appendChild(meta);

        var sub = el("div", "aichat-card-sub");
        sub.appendChild(el("span", p.in_stock ? "aichat-in" : "aichat-out",
            p.in_stock ? L.inStock : L.outStock));
        if (p.seller) sub.appendChild(el("span", null, " · " + p.seller));
        body.appendChild(sub);

        if (p.reason) body.appendChild(el("div", "aichat-card-reason", p.reason));

        var actions = el("div", "aichat-card-actions");
        var open = el("a", "aichat-btn aichat-btn-light", L.more);
        open.href = p.url;
        actions.appendChild(open);
        if (p.add_url && canBuy) {
            var buy = el("form", "aichat-buy");
            buy.method = "POST";
            buy.action = p.add_url;
            var token = el("input");
            token.type = "hidden";
            token.name = "_csrf";
            token.value = csrf;
            buy.appendChild(token);
            var btn = el("button", "aichat-btn", L.buy);
            btn.type = "submit";
            buy.appendChild(btn);
            actions.appendChild(buy);
        }
        body.appendChild(actions);
        card.appendChild(body);
        return card;
    }

    function suggestionChips(list) {
        var wrap = el("div", "aichat-chips");
        list.forEach(function (text) {
            var chip = el("button", "aichat-chip", text);
            chip.type = "button";
            chip.addEventListener("click", function () {
                if (!busy) send(text);
            });
            wrap.appendChild(chip);
        });
        return wrap;
    }

    function renderMessage(msg, isLast) {
        var L = labelsFor(msg.lang);
        var row = el("div", "aichat-msg aichat-msg-" + msg.role + (msg.error ? " aichat-msg-error" : ""));
        var bubble = el("div", "aichat-bubble", msg.text);
        if (msg.ai) {
            bubble.appendChild(el("span", "aichat-ai-badge", "ИИ"));
        }
        row.appendChild(bubble);

        if (msg.products && msg.products.length) {
            var cards = el("div", "aichat-cards");
            msg.products.forEach(function (p) { cards.appendChild(productCard(p, L)); });
            row.appendChild(cards);
        }
        if (msg.error && msg.retry) {
            var retry = el("button", "aichat-chip aichat-retry", L.retry);
            retry.type = "button";
            retry.addEventListener("click", function () {
                history.pop();
                var last = history.pop();
                persist();
                renderAll();
                if (last) send(last.text);
            });
            row.appendChild(retry);
        }
        if (isLast && msg.role === "bot" && msg.suggestions && msg.suggestions.length) {
            row.appendChild(suggestionChips(msg.suggestions));
        }
        log.appendChild(row);
    }

    function renderAll() {
        log.textContent = "";
        if (!history.length) {
            renderMessage({ role: "bot", text: WELCOME.text, suggestions: WELCOME.suggestions }, true);
        }
        history.forEach(function (m, i) { renderMessage(m, i === history.length - 1); });
        var last = log.lastElementChild;
        if (last && last.classList.contains("aichat-msg-bot") && history.length) {
            log.scrollTop = Math.max(0, last.offsetTop - 12);
        } else {
            scrollDown();
        }
    }

    function persist() {
        save(STORE_KEY, history.slice(-MAX_STORED));
    }

    function push(msg) {
        history.push(msg);
        persist();
        renderAll();
    }

    var typingRow = null;
    var slowTimer = null;

    function showTyping() {
        typingRow = el("div", "aichat-msg aichat-msg-bot aichat-typing");
        var bubble = el("div", "aichat-bubble");
        bubble.setAttribute("aria-label", "Консультант печатает");
        bubble.appendChild(el("span", "aichat-dot"));
        bubble.appendChild(el("span", "aichat-dot"));
        bubble.appendChild(el("span", "aichat-dot"));
        typingRow.appendChild(bubble);
        log.appendChild(typingRow);
        scrollDown();
        slowTimer = setTimeout(function () {
            if (typingRow) {
                typingRow.appendChild(el("div", "aichat-slow", "Подбираю ответ… модель иногда думает дольше обычного."));
                scrollDown();
            }
        }, 5000);
    }

    function hideTyping() {
        clearTimeout(slowTimer);
        if (typingRow && typingRow.parentNode) typingRow.parentNode.removeChild(typingRow);
        typingRow = null;
    }

    function updateCartBadge(count) {
        var link = document.querySelector('.nav a[href$="/cart"]');
        if (!link) return;
        var badge = link.querySelector(".nav-badge");
        if (!badge) {
            badge = el("span", "nav-badge");
            link.appendChild(badge);
        }
        badge.textContent = String(count);
    }

    function setBusy(value) {
        busy = value;
        sendBtn.disabled = value;
        input.setAttribute("aria-busy", value ? "true" : "false");
        root.classList.toggle("aichat-busy", value);
    }

    function send(text) {
        text = (text || "").replace(/\s+/g, " ").trim();
        if (!text || busy) return;
        if (text.length > 500) text = text.slice(0, 500);

        push({ role: "user", text: text });
        input.value = "";
        autosize();
        setBusy(true);
        showTyping();

        var controller = window.AbortController ? new AbortController() : null;
        var timeout = setTimeout(function () { if (controller) controller.abort(); }, 120000);

        fetch(endpoint, {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
            body: JSON.stringify({ message: text }),
            signal: controller ? controller.signal : undefined
        })
            .then(function (response) {
                return response.json().catch(function () { return {}; }).then(function (data) {
                    if (!response.ok || !data.ok) {
                        var err = new Error(data.error || "Сервер не ответил. Попробуйте ещё раз.");
                        err.retry = response.status !== 400 && response.status !== 429;
                        throw err;
                    }
                    return data;
                });
            })
            .then(function (data) {
                hideTyping();
                if (typeof data.cart_count === "number") updateCartBadge(data.cart_count);
                push({
                    role: "bot",
                    text: data.reply,
                    products: data.products || [],
                    suggestions: data.suggestions || [],
                    lang: data.lang,
                    ai: !!data.ai
                });
                // голос: сообщаем voice.js, что пришёл ответ бота
                document.dispatchEvent(new CustomEvent("aichat:reply", { detail: { text: data.reply, lang: data.lang } }));
            })
            .catch(function (error) {
                hideTyping();
                var message = error && error.name === "AbortError"
                    ? "Ответ занял слишком много времени. Попробуйте ещё раз."
                    : (error && error.message) || "Нет связи с сервером. Проверьте интернет.";
                if (error instanceof TypeError) message = "Нет связи с сервером. Проверьте интернет.";
                push({ role: "bot", text: message, error: true, retry: error.retry !== false });
            })
            .then(function () {
                clearTimeout(timeout);
                setBusy(false);
                if (!panel.hidden) input.focus();
            });
    }

    var statusEl = document.getElementById("aichat-status");
    var statusTimer = null;

    function refreshStatus() {
        if (!statusEl || !root.dataset.status) return;
        fetch(root.dataset.status, { credentials: "same-origin" })
            .then(function (r) { return r.json(); })
            .then(function (s) {
                var text;
                clearTimeout(statusTimer);
                if (s.config_error) {
                    text = "ИИ не настроен: " + s.config_error;
                } else if (s.cloud && s.last_error && s.local && !s.local_error) {
                    text = "Облако недоступно · работает локальная модель · " + (s.local_model || "");
                } else if (s.cloud) {
                    text = (s.last_error ? "Облачный ИИ недоступен · " : "ИИ работает · ") + (s.model || "");
                } else if (s.local) {
                    text = (s.local_error ? "Локальная модель недоступна · " : "Локальный ИИ работает · ") + (s.local_model || "");
                } else if (!s.enabled) {
                    text = "ИИ-модель выключена · ответы по данным каталога";
                } else if (s.ready) {
                    text = "ИИ-модель работает · RU · EN · KZ";
                } else if (s.error) {
                    text = "ИИ-модель не загрузилась · ответы по данным каталога";
                } else {
                    text = "ИИ-модель загружается… · пока отвечаю по каталогу";
                    statusTimer = setTimeout(refreshStatus, 10000);
                }
                statusEl.textContent = text;
                root.classList.toggle("aichat-model-on", !!(s.ready || s.cloud || s.local));
            })
            .catch(function () {});
    }

    function setOpen(open) {
        panel.hidden = !open;
        root.classList.toggle("aichat-open", open);
        toggle.setAttribute("aria-expanded", open ? "true" : "false");
        save(OPEN_KEY, open);
        if (open) {
            refreshStatus();
            renderAll();
            setTimeout(function () { input.focus(); }, 30);
        }
    }

    function autosize() {
        input.style.height = "auto";
        input.style.height = Math.min(input.scrollHeight, 120) + "px";
    }

    toggle.addEventListener("click", function () { setOpen(panel.hidden); });
    closeBtn.addEventListener("click", function () { setOpen(false); toggle.focus(); });
    clearBtn.addEventListener("click", function () {
        if (busy) return;
        history = [];
        persist();
        renderAll();
        fetch(resetUrl, { method: "POST", credentials: "same-origin", headers: { "X-CSRFToken": csrf } })
            .catch(function () { });
        input.focus();
    });

    form.addEventListener("submit", function (event) {
        event.preventDefault();
        send(input.value);
    });

    input.addEventListener("keydown", function (event) {
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            send(input.value);
        }
    });
    input.addEventListener("input", autosize);

    document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && !panel.hidden) {
            setOpen(false);
            toggle.focus();
        }
    });

    history = load(STORE_KEY, []);
    if (!Array.isArray(history)) history = [];
    if (load(OPEN_KEY, false)) setOpen(true);
})();
