(function () {
    "use strict";

    /* ---------- тема ---------- */
    var html = document.documentElement;
    var toggle = document.getElementById("theme-toggle");
    function setTheme(name) {
        if (name === "dark") html.setAttribute("data-theme", "dark");
        else html.removeAttribute("data-theme");
        try { localStorage.setItem("km-theme", name); } catch (e) {}
        if (toggle) toggle.setAttribute("aria-pressed", name === "dark" ? "true" : "false");
    }
    if (toggle) {
        toggle.setAttribute("aria-pressed", html.getAttribute("data-theme") === "dark" ? "true" : "false");
        toggle.addEventListener("click", function () {
            setTheme(html.getAttribute("data-theme") === "dark" ? "light" : "dark");
        });
    }

    /* ---------- избранное ---------- */
    var favs = {};
    (window.KM_FAVS || []).forEach(function (id) { favs[id] = true; });
    var badge = document.getElementById("fav-badge");
    var tokenMeta = document.querySelector('meta[name="csrf-token"]');

    function paint(btn) {
        var on = !!favs[btn.dataset.fav];
        btn.classList.toggle("is-fav", on);
        btn.setAttribute("aria-pressed", on ? "true" : "false");
        btn.setAttribute("aria-label", on ? "Убрать из избранного" : "В избранное");
        btn.title = on ? "Убрать из избранного" : "В избранное";
    }
    function paintAll() {
        document.querySelectorAll(".fav-btn").forEach(paint);
    }
    function setCount(n) {
        if (!badge) return;
        badge.textContent = n;
        badge.hidden = !n;
    }
    paintAll();

    document.addEventListener("click", function (e) {
        var btn = e.target.closest(".fav-btn");
        if (!btn) return;
        e.preventDefault();
        var id = btn.dataset.fav;
        var body = new URLSearchParams();
        body.set("next", location.pathname + location.search);
        btn.disabled = true;
        fetch("/favorites/toggle/" + encodeURIComponent(id), {
            method: "POST",
            credentials: "same-origin",
            headers: {
                "X-Requested-With": "fetch",
                "X-CSRFToken": tokenMeta ? tokenMeta.content : "",
                "Content-Type": "application/x-www-form-urlencoded"
            },
            body: body.toString()
        })
            .then(function (r) { return r.json().then(function (d) { return { status: r.status, data: d }; }); })
            .then(function (res) {
                if (res.status === 401 && res.data.login_url) { location.href = res.data.login_url; return; }
                if (res.status !== 200) return;
                if (res.data.active) favs[id] = true; else delete favs[id];
                // одна и та же карточка может встречаться на странице несколько раз
                document.querySelectorAll('.fav-btn[data-fav="' + id + '"]').forEach(paint);
                setCount(res.data.count);
                var onFavPage = location.pathname === "/favorites";
                if (onFavPage && !res.data.active) {
                    var card = btn.closest(".product");
                    if (card) card.remove();
                    if (!document.querySelector(".products .product")) location.reload();
                }
            })
            .catch(function () {})
            .then(function () { btn.disabled = false; });
    });
})();
