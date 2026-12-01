// Voice input for the login and register forms (uses voice_core.js).
(function () {
    "use strict";

    var statusBox = document.getElementById("voice-status");
    var langSelect = document.getElementById("voice-lang");
    var showBox = document.getElementById("show-secret");
    var micButtons = document.querySelectorAll(".mic-btn");
    var flowButton = document.getElementById("voice-flow");
    var unsupported = document.getElementById("voice-unsupported");
    var form = document.getElementById("auth-form");
    var busy = false;

    var LABELS = {
        login: "your login",
        password: "your password",
        password2: "your password again"
    };

    function say(message, isError) {
        if (!statusBox) { return; }
        statusBox.textContent = message;
        statusBox.className = "voice-status" + (isError ? " voice-status-error" : "");
    }

    if (!form) { return; }
    if (!window.VoiceCore || !VoiceCore.supported) {
        micButtons.forEach(function (button) { button.hidden = true; });
        if (flowButton) { flowButton.hidden = true; }
        if (unsupported) { unsupported.hidden = false; }
        return;
    }
    if (flowButton) { flowButton.hidden = false; }
    VoiceCore.bindLanguage(langSelect);

    // "Show what was heard" switches the password fields between dots and text
    if (showBox) {
        showBox.addEventListener("change", function () {
            ["password", "password2"].forEach(function (id) {
                var input = document.getElementById(id);
                if (input) { input.type = showBox.checked ? "text" : "password"; }
            });
        });
    }

    function setBusy(value) {
        busy = value;
        micButtons.forEach(function (button) { button.disabled = value; });
        if (flowButton) { flowButton.disabled = value; }
    }

    function pause(milliseconds) {
        return new Promise(function (resolve) { setTimeout(resolve, milliseconds); });
    }

    // Say one field: record, convert, send, fill in
    async function listenInto(fieldId) {
        var text = await VoiceCore.listen(langSelect ? langSelect.value : "en", {
            onStage: function (stage) {
                if (stage === "listening") {
                    say("Listening... say " + LABELS[fieldId] + " now.");
                } else {
                    say("Recognizing... (the first time can take a while)");
                }
            }
        });
        document.getElementById(fieldId).value = text;
    }

    // One microphone button next to a single field
    micButtons.forEach(function (button) {
        button.addEventListener("click", async function () {
            if (busy) { return; }
            setBusy(true);
            try {
                await listenInto(button.dataset.target);
                say("Got it. Check the field, or press the microphone again to redo it.");
            } catch (err) {
                say(VoiceCore.explain(err), true);
            } finally {
                setBusy(false);
            }
        });
    });

    // The big button: say every field in order, then (optionally) submit
    if (flowButton) {
        flowButton.addEventListener("click", async function () {
            if (busy) { return; }
            var steps = flowButton.dataset.steps.split(",");
            setBusy(true);
            try {
                for (var i = 0; i < steps.length; i++) {
                    await listenInto(steps[i]);
                    await pause(400);
                }
                if (flowButton.dataset.submit === "1") {
                    say("Logging in...");
                    form.requestSubmit();
                } else {
                    say("All fields are filled. Check them, then press the button below.");
                }
            } catch (err) {
                say(VoiceCore.explain(err), true);
            } finally {
                setBusy(false);
            }
        });
    }
}());
