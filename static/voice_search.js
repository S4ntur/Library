// "Find a book by describing it": speak (or type) a description, then search.
// Uses voice_core.js for the microphone and Whisper.
(function () {
    "use strict";

    var form = document.getElementById("describe-form");
    if (!form) { return; }
    var input = document.getElementById("describe-input");
    var micButton = document.getElementById("describe-mic");
    var statusBox = document.getElementById("describe-status");
    var langSelect = document.getElementById("describe-lang");
    var unsupported = document.getElementById("describe-unsupported");
    var busy = false;

    function say(message, isError) {
        statusBox.textContent = message;
        statusBox.className = "voice-status" + (isError ? " voice-status-error" : "");
    }

    if (!window.VoiceCore || !VoiceCore.supported) {
        micButton.hidden = true;
        if (unsupported) { unsupported.hidden = false; }
        return;
    }
    micButton.hidden = false;
    VoiceCore.bindLanguage(langSelect);

    micButton.addEventListener("click", async function () {
        if (busy) { return; }
        busy = true;
        micButton.disabled = true;
        try {
            // descriptions are longer than a password: allow up to 25 seconds, wait a bit longer for pauses
            var text = await VoiceCore.listen(langSelect.value, {
                maxSeconds: 25,
                silenceSeconds: 1.8,
                onStage: function (stage) {
                    if (stage === "listening") {
                        say("Listening... describe the book you are looking for.");
                    } else {
                        say("Recognizing... (the first time can take a while)");
                    }
                }
            });
            input.value = text;
            say("Searching for: " + text);
            form.requestSubmit();
        } catch (err) {
            say(VoiceCore.explain(err), true);
        } finally {
            busy = false;
            micButton.disabled = false;
        }
    });
}());
