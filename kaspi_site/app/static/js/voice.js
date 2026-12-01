
(function () {
    "use strict";

    var root = document.getElementById("aichat");
    if (!root) return;

    var form = document.getElementById("aichat-form");
    var input = document.getElementById("aichat-input");
    var SVG_ATTR = 'viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"';
    var SVG_VOLUME_ON = '<svg ' + SVG_ATTR + '><path d="M4 9.5v5h4l5 4v-13l-5 4H4z"/><path d="M16.5 9a4 4 0 0 1 0 6M19 6.5a8 8 0 0 1 0 11"/></svg>';
    var SVG_VOLUME_OFF = '<svg ' + SVG_ATTR + '><path d="M4 9.5v5h4l5 4v-13l-5 4H4z"/><path d="M17 9.5l5 5M22 9.5l-5 5"/></svg>';
    var micBtn = document.getElementById("aichat-mic");
    var langBtn = document.getElementById("aichat-voice-lang");
    var speakBtn = document.getElementById("aichat-speak");
    var clearBtn = document.getElementById("aichat-clear");
    var closeBtn = document.getElementById("aichat-close");
    var toggleBtn = document.getElementById("aichat-toggle");

    if (!form || !input) return;

    var speakUrl = root.dataset.speak;
    var csrfMeta = document.querySelector('meta[name="csrf-token"]');
    var csrf = csrfMeta ? csrfMeta.getAttribute("content") : "";

    var LANGS = [
        ["ru", "ru-RU"],
        ["en", "en-US"],
        ["kk", "kk-KZ"]
    ];

    var LANG_KEY = "aichat:voice-lang";
    var SPEAK_KEY = "aichat:speak";

    var langIndex = 0;
    var speakOn = false;
    var serverTts = !!speakUrl;
    var viaVoice = false;

    var recorder = null;
    var stream = null;
    var audioChunks = [];
    var recording = false;
    var starting = false;
    var conversationMode = false;
    var processing = false;

    var audioContext = null;
    var analyser = null;
    var monitorTimer = null;
    var speechDetected = false;
    var lastVoiceAt = 0;
    var recordingStartedAt = 0;

    var audio = null;
    var audioUrl = null;
    var token = 0;

    var SILENCE_MS = 1250;
    var SPEECH_THRESHOLD = 0.025;
    var MAX_RECORDING_MS = 25000;

    function lsGet(key) {
        try {
            return localStorage.getItem(key);
        } catch (e) {
            return null;
        }
    }

    function lsSet(key, value) {
        try {
            localStorage.setItem(key, value);
        } catch (e) {}
    }

    function setListening(value) {
        root.classList.toggle("aichat-listening", value);

        if (micBtn) {
            micBtn.setAttribute(
                "aria-pressed",
                conversationMode ? "true" : "false"
            );

            micBtn.title = conversationMode
                ? "Завершить разговор"
                : "Начать разговор";
        }
    }

    function fireInput() {
        input.dispatchEvent(new Event("input", {
            bubbles: true
        }));
    }

    function stopVAD() {
        if (monitorTimer) {
            clearInterval(monitorTimer);
            monitorTimer = null;
        }

        if (audioContext) {
            try {
                audioContext.close();
            } catch (e) {}

            audioContext = null;
            analyser = null;
        }
    }

    function cleanupRecorder() {
        stopVAD();

        if (stream) {
            stream.getTracks().forEach(function (track) {
                track.stop();
            });

            stream = null;
        }

        recorder = null;
        recording = false;
        starting = false;

        setListening(false);
    }

    function resumeConversation(delay) {
        if (
            !conversationMode ||
            processing ||
            recording ||
            starting
        ) {
            return;
        }

        window.setTimeout(function () {
            if (
                conversationMode &&
                !processing &&
                !recording &&
                !starting
            ) {
                startListening();
            }
        }, delay || 500);
    }

    async function startListening() {
        if (
            !conversationMode ||
            recording ||
            starting ||
            processing
        ) {
            return;
        }

        starting = true;
        stopSpeaking();

        try {
            stream = await navigator.mediaDevices.getUserMedia({
                audio: {
                    echoCancellation: true,
                    noiseSuppression: true,
                    autoGainControl: true
                }
            });

            if (!conversationMode) {
                cleanupRecorder();
                return;
            }

            audioChunks = [];
            speechDetected = false;
            lastVoiceAt = 0;
            recordingStartedAt = Date.now();

            var mimeType = "audio/webm";

            if (
                MediaRecorder.isTypeSupported(
                    "audio/webm;codecs=opus"
                )
            ) {
                mimeType = "audio/webm;codecs=opus";
            }

            recorder = new MediaRecorder(stream, {
                mimeType: mimeType
            });

            recorder.ondataavailable = function (event) {
                if (event.data && event.data.size > 0) {
                    audioChunks.push(event.data);
                }
            };

            recorder.onstop = handleRecordingStop;

            recorder.start(250);

            audioContext = new (
                window.AudioContext ||
                window.webkitAudioContext
            )();

            var source = audioContext.createMediaStreamSource(stream);

            analyser = audioContext.createAnalyser();
            analyser.fftSize = 2048;

            source.connect(analyser);

            var samples = new Uint8Array(analyser.fftSize);

            recording = true;
            starting = false;

            setListening(true);

            input.placeholder = "Слушаю... Говорите";

            monitorTimer = window.setInterval(function () {
                if (!recording || !analyser) return;

                analyser.getByteTimeDomainData(samples);

                var sum = 0;

                for (var i = 0; i < samples.length; i++) {
                    var value = (samples[i] - 128) / 128;
                    sum += value * value;
                }

                var rms = Math.sqrt(sum / samples.length);
                var now = Date.now();

                if (rms > SPEECH_THRESHOLD) {
                    speechDetected = true;
                    lastVoiceAt = now;
                }

                if (
                    speechDetected &&
                    now - lastVoiceAt >= SILENCE_MS
                ) {
                    stopListening();
                    return;
                }

                if (
                    now - recordingStartedAt >= MAX_RECORDING_MS
                ) {
                    stopListening();
                }

            }, 100);

        } catch (error) {
            console.error("Microphone error:", error);

            cleanupRecorder();

            input.placeholder = "Не удалось включить микрофон";

            resumeConversation(1200);
        }
    }

    function stopListening() {
        if (recorder && recording) {
            recording = false;

            stopVAD();
            setListening(false);

            try {
                recorder.stop();
            } catch (e) {
                cleanupRecorder();
            }
        }
    }

    async function handleRecordingStop() {
        var blob = new Blob(audioChunks, {
            type: "audio/webm"
        });

        cleanupRecorder();

        if (blob.size < 500) {
            input.placeholder = "Слушаю...";
            resumeConversation(500);
            return;
        }

        processing = true;

        input.placeholder = "Распознаю речь...";

        var formData = new FormData();

        formData.append("audio", blob, "voice.webm");
        formData.append("lang", LANGS[langIndex][0]);

        try {
            var response = await fetch("/api/voice/transcribe", {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "X-CSRFToken": csrf
                },
                body: formData
            });

            var data = await response.json();

            if (!response.ok || !data.ok) {
                throw new Error(
                    data.error || "Ошибка распознавания"
                );
            }

            var recognizedText = (data.text || "").trim();

            if (!recognizedText) {
                input.placeholder =
                    "Речь не распознана. Слушаю...";

                processing = false;

                resumeConversation(600);
                return;
            }

            input.value = recognizedText;

            fireInput();

            viaVoice = true;

            if (form.requestSubmit) {
                form.requestSubmit();
            } else {
                form.dispatchEvent(new Event("submit", {
                    bubbles: true,
                    cancelable: true
                }));
            }

            input.placeholder = "Отправлено. Жду ответ...";

        } catch (error) {
            console.error("STT error:", error);

            input.placeholder =
                error.message || "Ошибка распознавания";

            processing = false;

            resumeConversation(1000);
        }
    }

    function stopConversation() {
        conversationMode = false;
        processing = false;

        setListening(false);
        stopSpeaking();

        if (recorder && recording) {
            stopListening();
        } else {
            cleanupRecorder();
        }

        input.placeholder = "Напишите сообщение...";
    }

    function cleanForSpeech(text) {
        return (text || "")
            .replace(/₸/g, " тенге")
            .replace(/[\u{1F000}-\u{1FFFF}\u{2600}-\u{27BF}\u{FE0F}★✦➤]/gu, "")
            .replace(/\s+/g, " ")
            .trim();
    }

    function setSpeaking(value) {
        root.classList.toggle("aichat-speaking", value);
    }

    function stopSpeaking() {
        token++;

        if (audio) {
            audio.pause();
            audio.onended = null;
            audio.onerror = null;
            audio = null;
        }

        if (audioUrl) {
            URL.revokeObjectURL(audioUrl);
            audioUrl = null;
        }

        if (window.speechSynthesis) {
            window.speechSynthesis.cancel();
        }

        setSpeaking(false);
    }

    function speechFinished(my) {
        if (my !== token) return;

        setSpeaking(false);

        if (audioUrl) {
            URL.revokeObjectURL(audioUrl);
            audioUrl = null;
        }

        audio = null;

        processing = false;

        resumeConversation(500);
    }

    function speakWithBrowser(text, lang, my) {
        if (!window.speechSynthesis || my !== token) {
            speechFinished(my);
            return;
        }

        var utterance = new SpeechSynthesisUtterance(text);

        var selected = LANGS.find(function (item) {
            return item[0] === lang;
        }) || LANGS[0];

        utterance.lang = selected[1];

        var voices = window.speechSynthesis.getVoices() || [];
        var prefix = selected[1].slice(0, 2);
        var chosen = null;

        // Предпочитаем локальные голоса системы: они работают без интернета
        // (сетевые, например «Google русский», офлайн молчат).
        for (var i = 0; i < voices.length; i++) {
            if (voices[i].lang && voices[i].lang.indexOf(prefix) === 0) {
                if (voices[i].localService) {
                    chosen = voices[i];
                    break;
                }
                if (!chosen && navigator.onLine !== false) {
                    chosen = voices[i];
                }
            }
        }

        if (chosen) {
            utterance.voice = chosen;
        }

        utterance.onstart = function () {
            if (my === token) {
                setSpeaking(true);
            }
        };

        utterance.onend = function () {
            speechFinished(my);
        };

        utterance.onerror = function () {
            speechFinished(my);
        };

        window.speechSynthesis.speak(utterance);
    }

    // Если облачный голос не ответил — 2 минуты говорим голосом браузера (локально),
    // чтобы не ждать таймаут на каждом сообщении, потом пробуем облако снова.
    var ttsPauseTimer = null;

    function pauseServerTts() {
        if (!serverTts || ttsPauseTimer) return;
        serverTts = false;
        ttsPauseTimer = window.setTimeout(function () {
            serverTts = true;
            ttsPauseTimer = null;
        }, 120000);
    }

    function speak(rawText, lang) {
        var text = cleanForSpeech(rawText);

        if (!text) {
            processing = false;
            resumeConversation(300);
            return;
        }

        stopSpeaking();

        var my = token;

        if (!serverTts) {
            speakWithBrowser(text, lang, my);
            return;
        }

        fetch(speakUrl, {
            method: "POST",
            credentials: "same-origin",
            headers: {
                "Content-Type": "application/json",
                "X-CSRFToken": csrf
            },
            body: JSON.stringify({
                text: text,
                lang: lang || "ru"
            })
        })
        .then(function (response) {
            if (response.status === 503) {
                serverTts = false;
            }

            if (!response.ok) {
                pauseServerTts();
                throw new Error("TTS error: " + response.status);
            }

            return response.blob();
        })
        .then(function (blob) {
            if (my !== token) return;

            audioUrl = URL.createObjectURL(blob);

            audio = new Audio(audioUrl);

            audio.onplay = function () {
                if (my === token) {
                    setSpeaking(true);
                }
            };

            audio.onended = function () {
                speechFinished(my);
            };

            audio.onerror = function () {
                if (my === token) {
                    speakWithBrowser(text, lang, my);
                }
            };

            var playPromise = audio.play();

            if (playPromise && playPromise.catch) {
                playPromise.catch(function () {
                    if (my === token) {
                        speakWithBrowser(text, lang, my);
                    }
                });
            }
        })
        .catch(function () {
            pauseServerTts();
            if (my === token) {
                speakWithBrowser(text, lang, my);
            }
        });
    }

    function renderSpeakBtn() {
        if (!speakBtn) return;

        speakBtn.innerHTML = speakOn ? SVG_VOLUME_ON : SVG_VOLUME_OFF;

        speakBtn.setAttribute(
            "aria-pressed",
            speakOn ? "true" : "false"
        );

        speakBtn.title = speakOn
            ? "Озвучка включена"
            : "Озвучивать ответы";
    }

    function renderLangBtn() {
        if (langBtn) {
            langBtn.textContent =
                LANGS[langIndex][0].toUpperCase();
        }
    }

    if (
        navigator.mediaDevices &&
        navigator.mediaDevices.getUserMedia &&
        window.MediaRecorder &&
        micBtn
    ) {
        micBtn.hidden = false;

        if (langBtn) {
            langBtn.hidden = false;
        }

        micBtn.addEventListener("click", function () {
            if (conversationMode) {
                stopConversation();
            } else {
                conversationMode = true;

                input.placeholder = "Подключаю микрофон...";

                startListening();
            }
        });

    } else if (micBtn) {
        micBtn.hidden = true;
    }

    if (langBtn) {
        var savedLang = lsGet(LANG_KEY);

        for (var i = 0; i < LANGS.length; i++) {
            if (LANGS[i][0] === savedLang) {
                langIndex = i;
            }
        }

        renderLangBtn();

        langBtn.addEventListener("click", function () {
            langIndex = (langIndex + 1) % LANGS.length;

            lsSet(LANG_KEY, LANGS[langIndex][0]);

            renderLangBtn();
        });
    }

    speakOn = lsGet(SPEAK_KEY) === "1";

    renderSpeakBtn();

    if (speakBtn) {
        speakBtn.addEventListener("click", function () {
            speakOn = !speakOn;

            lsSet(
                SPEAK_KEY,
                speakOn ? "1" : "0"
            );

            renderSpeakBtn();

            if (!speakOn) {
                stopSpeaking();
            }
        });
    }

    /* Связь с ИИ-чатом */

    document.addEventListener("aichat:reply", function (event) {
        var data = event.detail || {};

        var shouldSpeak = speakOn || viaVoice;

        viaVoice = false;

        if (shouldSpeak) {
            speak(data.text, data.lang);
        } else {
            processing = false;
            resumeConversation(500);
        }
    });

    input.addEventListener("keydown", function (event) {
        if (event.key === "Enter") {
            viaVoice = false;
        }
    });

    if (clearBtn) {
        clearBtn.addEventListener(
            "click",
            stopConversation
        );
    }

    if (closeBtn) {
        closeBtn.addEventListener(
            "click",
            stopConversation
        );
    }

    if (toggleBtn) {
        toggleBtn.addEventListener(
            "click",
            stopConversation
        );
    }

    window.addEventListener("beforeunload", function () {
        conversationMode = false;

        stopSpeaking();
        cleanupRecorder();
    });

})();