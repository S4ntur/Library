// Shared voice code: record the microphone, convert to a 16 kHz WAV file, and ask this
// site's /transcribe route (Whisper) to turn it into text. Used by the login, register
// and "find a book by describing it" pages. Nothing is saved.
window.VoiceCore = (function () {
    "use strict";

    var TARGET_RATE = 16000;        // Whisper works with 16 kHz audio
    var LOUD_ENOUGH = 0.015;        // volume that counts as "someone is speaking"
    var NO_SPEECH_SECONDS = 6;      // give up if nothing is said for this long

    var AudioCtx = window.AudioContext || window.webkitAudioContext;
    var supported = !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia &&
                       window.MediaRecorder && AudioCtx && window.OfflineAudioContext);

    function meta(name) {
        var element = document.querySelector('meta[name="' + name + '"]');
        return element ? element.getAttribute("content") : "";
    }

    // ---- turn raw samples into a WAV file (16-bit, mono) ---------------------------
    function encodeWav(samples, sampleRate) {
        var buffer = new ArrayBuffer(44 + samples.length * 2);
        var view = new DataView(buffer);
        function writeText(offset, text) {
            for (var i = 0; i < text.length; i++) { view.setUint8(offset + i, text.charCodeAt(i)); }
        }
        writeText(0, "RIFF");
        view.setUint32(4, 36 + samples.length * 2, true);
        writeText(8, "WAVE");
        writeText(12, "fmt ");
        view.setUint32(16, 16, true);            // size of this block
        view.setUint16(20, 1, true);             // 1 = plain PCM
        view.setUint16(22, 1, true);             // 1 channel (mono)
        view.setUint32(24, sampleRate, true);
        view.setUint32(28, sampleRate * 2, true);
        view.setUint16(32, 2, true);             // bytes per sample
        view.setUint16(34, 16, true);            // bits per sample
        writeText(36, "data");
        view.setUint32(40, samples.length * 2, true);
        for (var j = 0; j < samples.length; j++) {
            var value = Math.max(-1, Math.min(1, samples[j]));
            view.setInt16(44 + j * 2, value < 0 ? value * 0x8000 : value * 0x7FFF, true);
        }
        return new Blob([view], { type: "audio/wav" });
    }

    // ---- microphone recording that stops by itself ---------------------------------
    async function recordPhrase(maxSeconds, silenceSeconds) {
        var stream = await navigator.mediaDevices.getUserMedia({
            audio: { echoCancellation: true, noiseSuppression: true }
        });
        var context = new AudioCtx();
        var analyser = context.createAnalyser();
        analyser.fftSize = 1024;
        context.createMediaStreamSource(stream).connect(analyser);

        var recorder = new MediaRecorder(stream);
        var chunks = [];
        recorder.ondataavailable = function (event) {
            if (event.data && event.data.size) { chunks.push(event.data); }
        };
        var stopped = new Promise(function (resolve) { recorder.onstop = resolve; });

        var level = new Float32Array(analyser.fftSize);
        var startedAt = performance.now();
        var lastLoud = startedAt;
        var heardSpeech = false;
        recorder.start();

        var timer = setInterval(function () {
            analyser.getFloatTimeDomainData(level);
            var sum = 0;
            for (var i = 0; i < level.length; i++) { sum += level[i] * level[i]; }
            var now = performance.now();
            if (Math.sqrt(sum / level.length) > LOUD_ENOUGH) {
                heardSpeech = true;
                lastLoud = now;
            }
            var elapsed = (now - startedAt) / 1000;
            var quietFor = (now - lastLoud) / 1000;
            if ((heardSpeech && quietFor > silenceSeconds) ||
                elapsed > maxSeconds ||
                (!heardSpeech && elapsed > NO_SPEECH_SECONDS)) {
                if (recorder.state !== "inactive") { recorder.stop(); }
            }
        }, 100);

        await stopped;
        clearInterval(timer);
        stream.getTracks().forEach(function (track) { track.stop(); });
        context.close();

        if (!heardSpeech) { throw new Error("no-speech"); }
        return new Blob(chunks, { type: recorder.mimeType });
    }

    async function toWav(recording) {
        var data = await recording.arrayBuffer();
        var context = new AudioCtx();
        var decoded = await new Promise(function (resolve, reject) {
            context.decodeAudioData(data, resolve, reject);
        });
        context.close();
        var length = Math.max(1, Math.ceil(decoded.duration * TARGET_RATE));
        var offline = new OfflineAudioContext(1, length, TARGET_RATE);   // also mixes to mono
        var source = offline.createBufferSource();
        source.buffer = decoded;
        source.connect(offline.destination);
        source.start();
        var rendered = await offline.startRendering();
        return encodeWav(rendered.getChannelData(0), TARGET_RATE);
    }

    async function transcribe(wav, language) {
        var body = new FormData();
        body.append("audio", wav, "speech.wav");
        body.append("lang", language || "en");
        var response = await fetch(meta("transcribe-url"), {
            method: "POST",
            headers: { "X-CSRF-Token": meta("csrf-token") },
            credentials: "same-origin",
            body: body
        });
        var result = {};
        try { result = await response.json(); } catch (err) { /* not JSON */ }
        if (!response.ok) {
            var failure = new Error("server");
            failure.detail = result.error || ("The server answered with error " + response.status + ".");
            throw failure;
        }
        return result.text || "";
    }

    // Record one phrase and return the recognised text.
    // options: maxSeconds, silenceSeconds, onStage("listening" | "recognizing")
    async function listen(language, options) {
        options = options || {};
        var stage = options.onStage || function () {};
        stage("listening");
        var recording = await recordPhrase(options.maxSeconds || 10, options.silenceSeconds || 1.3);
        stage("recognizing");
        var text = (await transcribe(await toWav(recording), language)).trim();
        if (!text) { throw new Error("no-speech"); }
        return text;
    }

    function explain(error) {
        if (error.detail) { return error.detail; }
        // Browser errors have a specific name (NotAllowedError, ...); our own use the message
        var key = (error.name && error.name !== "Error") ? error.name : error.message;
        switch (key) {
            case "NotAllowedError":
            case "SecurityError":
                return "The microphone is blocked. Click the lock icon next to the address bar and allow the microphone.";
            case "NotFoundError":
            case "OverconstrainedError":
                return "No microphone was found.";
            case "NotReadableError":
                return "The microphone is being used by another program.";
            case "no-speech":
                return "I didn't hear anything. Try again and speak a little closer to the microphone.";
            case "EncodingError":
                return "The recording could not be read. Try again.";
            default:
                return "Voice input failed (" + (error.message || error.name) + "). You can also type.";
        }
    }

    // Remember the chosen language between visits (shared by all voice features)
    function bindLanguage(select) {
        if (!select) { return; }
        try {
            var saved = localStorage.getItem("voiceLanguage");
            if (saved && select.querySelector('option[value="' + saved + '"]')) { select.value = saved; }
        } catch (err) { /* storage may be unavailable; ignore */ }
        select.addEventListener("change", function () {
            try { localStorage.setItem("voiceLanguage", select.value); } catch (err) { /* ignore */ }
        });
    }

    return {
        supported: supported,
        encodeWav: encodeWav,
        listen: listen,
        explain: explain,
        bindLanguage: bindLanguage
    };
}());
