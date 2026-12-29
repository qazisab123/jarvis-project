"""Say "Hey Jarvis", then a command. Needs jarvis_apps.py in the same folder."""
import io
import os
import re
import socket
import subprocess
import wave
from datetime import datetime
from urllib.parse import quote

import numpy as np
import openwakeword.utils
import requests
import sounddevice as sd
from openwakeword.model import Model
from rich.console import Console

from openjarvis.cli._voice_chat import VOICE_EXIT, VoiceSession, record_voice, speak
from openjarvis.core.config import load_config

from jarvis_apps import APPS, OPEN, find_app, find_web, open_app

RATE = 16000
CHUNK = 1280        # 80 ms, the size the wake word model expects
THRESHOLD = 0.5     # lower = wakes more easily, higher = fewer false wakes
MODEL = "qwen3.5:2b"
SYSTEM = (
    "You are Jarvis, a calm and polite assistant. Call the user Sir. "
    "Answer in one or two short sentences of plain text, without emojis. "
    "If you do not know something, say you do not know. You cannot open, send, "
    "delete or change anything yourself, so never claim that you did."
)
MEMORY_FILE = os.path.expanduser("~/.openjarvis/jarvis_memory.txt")
REMEMBER = r"^\W*(?:please\s+)?(?:remember|yaad rakh\w*)\b(?:\s+that\b)?[\s,:]*(.+)"


def load_facts():
    if not os.path.exists(MEMORY_FILE):
        return ""
    with open(MEMORY_FILE, encoding="utf-8") as file:
        return file.read().strip()


def save_fact(fact):
    with open(MEMORY_FILE, "a", encoding="utf-8") as file:
        file.write(fact.strip() + "\n")
CONTACTS_FILE = os.path.expanduser("~/.openjarvis/contacts.txt")
SEND = (r"^\W*(?:(?:hey )?jarvis\W+)?(?:please )?"
        r"(?:send (?:a )?(?:whats ?app )?message to|whats ?app message to|message)\s+(.+)$")


def load_contacts():
    """Lines look like: ali=923001234567"""
    contacts = {}
    if os.path.exists(CONTACTS_FILE):
        with open(CONTACTS_FILE, encoding="utf-8") as file:
            for line in file:
                name, _, number = line.partition("=")
                number = re.sub(r"\D", "", number)
                if name.strip() and number:
                    contacts[name.strip().lower()] = number
    return contacts


def parse_message(rest, contacts):
    """Return (name, message) if rest starts with a saved contact name."""
    for name in sorted(contacts, key=len, reverse=True):
        found = re.match(re.escape(name) + r"\b(.*)$", rest, re.IGNORECASE)
        if found:
            message = re.sub(r"^\W*(?:(?:saying|that)\b)?[\s,:.]*", "",
                             found.group(1), flags=re.IGNORECASE)
            return name, message.strip()
    return None, ""
def whatsapp_app():
    """ZapZap's desktop file name if it is installed, otherwise ""."""
    name = "com.rtosta.zapzap.desktop"
    folders = ["/usr/share/applications", "/usr/local/share/applications",
               "/var/lib/flatpak/exports/share/applications",
               "/var/lib/snapd/desktop/applications",
               os.path.expanduser("~/.local/share/applications"),
               os.path.expanduser("~/.local/share/flatpak/exports/share/applications")]
    found = any(os.path.exists(os.path.join(folder, name)) for folder in folders)
    return name if found else ""


def ask(history, text):
    """Ask the local model through Ollama. Works without internet."""
    history.append({"role": "user", "content": text})
    system = SYSTEM
    facts = load_facts()
    if facts:
        system += " Things the user asked you to remember (their words):\n" + facts
    reply = requests.post(
        "http://127.0.0.1:11434/api/chat",
        json={"model": MODEL, "stream": False, "think": False,
              "messages": [{"role": "system", "content": system}] + history[-10:]},
        timeout=300,
    )
    reply.raise_for_status()
    answer = reply.json()["message"]["content"].strip()
    history.append({"role": "assistant", "content": answer})
    return answer


MORNING_HOUR = 8     # morning update time (24 hour clock)
LAST_HOUR = 12       # after this it is skipped for the day
STAMP_FILE = os.path.expanduser("~/.openjarvis/jarvis_last_morning.txt")


CALENDAR_FILE = os.path.expanduser("~/.openjarvis/calendar_url.txt")
CALENDAR_ASK = r"\b(calendar|schedule|my day|meetings?)\b"


def events_today(ics, now):
    """One line per event on the day of `now`, read from iCal data."""
    import icalendar
    import recurring_ical_events

    calendar = icalendar.Calendar.from_ical(ics)
    found = []
    for event in recurring_ical_events.of(calendar).at(now.date()):
        if str(event.get("STATUS", "")).upper() == "CANCELLED":
            continue
        start = event["DTSTART"].dt
        title = str(event.get("SUMMARY", "untitled event"))
        if isinstance(start, datetime):
            local = start.astimezone() if start.tzinfo else start
            found.append((local.strftime("%H:%M"), f"{title} at {local:%I:%M %p}"))
        else:
            found.append(("", f"{title}, all day"))
    return [line for _, line in sorted(found)]


def calendar_summary():
    """Today's events as a sentence. Only reads, never changes anything."""
    if not os.path.exists(CALENDAR_FILE):
        return "Your calendar is not connected yet."
    try:
        with open(CALENDAR_FILE) as file:
            url = file.read().strip()
        reply = requests.get(url, timeout=20)
        reply.raise_for_status()
        events = events_today(reply.content, datetime.now().astimezone())
    except Exception:  # never print the error: it can contain the secret address
        return "I could not read your calendar right now."
    if not events:
        return "You have nothing on your calendar today."
    return "Today on your calendar: " + "; ".join(events) + "."


VOICE_FOLDER = os.path.expanduser("~/.openjarvis/voices")
OFFLINE_VOICES = {"hindi": "hi_IN-pratham-medium", "english": "en_US-ryan-medium"}
_loaded_voices = {}


def online():
    try:
        socket.create_connection(("api.elevenlabs.io", 443), timeout=2).close()
        return True
    except OSError:
        return False


def say_offline(text, console):
    """Speak with Piper on the laptop itself. No internet needed."""
    try:
        from piper import PiperVoice
        from openjarvis.speech.voice_io import play_wav

        hindi = re.search(r"[\u0900-\u097F]", text)
        name = OFFLINE_VOICES["hindi" if hindi else "english"]
        if name not in _loaded_voices:
            path = os.path.join(VOICE_FOLDER, name + ".onnx")
            _loaded_voices[name] = PiperVoice.load(path)
        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav_file:
            _loaded_voices[name].synthesize_wav(text, wav_file)
        play_wav(audio.getvalue())
    except Exception as error:
        console.print(f"Offline awaaz nahi chali: {error}", markup=False)


def say(text, console, session):
    """Charlie when there is internet, the laptop's own voice when there is not."""
    if online():
        speak(text, console, session)
    else:
        say_offline(text, console)


def morning_due(now=None):
    now = now or datetime.now()
    if not MORNING_HOUR <= now.hour < LAST_HOUR:
        return False
    if os.path.exists(STAMP_FILE):
        with open(STAMP_FILE) as file:
            return file.read().strip() != now.date().isoformat()
    return True


def morning_update(console, session):
    now = datetime.now()
    with open(STAMP_FILE, "w") as file:
        file.write(now.date().isoformat())
    try:
        reply = requests.get("https://wttr.in/?format=%C,+%t&m", timeout=10)
        reply.raise_for_status()
        weather = reply.text.strip()
    except requests.RequestException:
        weather = "weather is not available right now"
    lines = [f"Good morning Sir. Today is {now:%A, %d %B}.",
             f"The time is {now:%I:%M %p}.",
             f"Weather: {weather}."]
    facts = load_facts()
    if facts:
        lines.append("You asked me to remember: " + "; ".join(facts.splitlines()[-3:]))
    lines.append(calendar_summary())
    text = " ".join(lines)
    console.print(text, markup=False)
    say(text, console, session)


def wait_for_wake_word(model):
    model.reset()
    with sd.InputStream(samplerate=RATE, channels=1, dtype="int16",
                        blocksize=CHUNK) as mic:
        count = 0
        while True:
            count += 1
            if count % 250 == 0 and morning_due():   # about every 20 seconds
                return "morning"
            audio, _ = mic.read(CHUNK)
            if model.predict(np.squeeze(audio))["hey_jarvis"] >= THRESHOLD:
                return "wake"


def main():
    console = Console()
    openwakeword.utils.download_models(["hey_jarvis_v0.1"])  # needs net only once
    model = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
    session = VoiceSession(load_config())
    session.warm_up()
    history = []
    whatsapp = whatsapp_app()
    if whatsapp:
        APPS["WhatsApp"] = (APPS["WhatsApp"][0], ["gtk-launch", whatsapp])

    try:
        while True:
            if morning_due():
                morning_update(console, session)
            console.print('\n"Hey Jarvis" bolo...  (band karne ke liye Ctrl+C)')
            if wait_for_wake_word(model) == "morning":
                continue
            console.print("Ji sir?")
            say("जी सर?", console, session)

            text = record_voice(console, session)
            if text is VOICE_EXIT:
                break
            if not text:
                continue
            if re.match(r"^\W*good morning\b", text, re.IGNORECASE):
                morning_update(console, session)
                continue

            if (re.search(CALENDAR_ASK, text, re.IGNORECASE)
                    and not re.match(SEND, text, re.IGNORECASE)
                    and not re.match(REMEMBER, text, re.IGNORECASE)
                    and not re.search(OPEN, text.lower())):
                summary = calendar_summary()
                console.print(summary, markup=False)
                say(summary, console, session)
                continue

            fact = re.match(REMEMBER, text, re.IGNORECASE)
            if fact:
                save_fact(fact.group(1))
                console.print("Sir, yaad rakh liya.")
                say("जी सर, याद रख लिया।", console, session)
                continue

            send = re.match(SEND, text, re.IGNORECASE)
            if send:
                contacts = load_contacts()
                name, message = parse_message(send.group(1), contacts)
                if not name or not message:
                    console.print("Sir, naam ya message samajh nahi aaya. Saved naam: "
                                  + (", ".join(contacts) or "koi nahi"))
                    say("सर, नाम या मैसेज समझ नहीं आया।", console, session)
                    continue
                query = f"phone={contacts[name]}&text={quote(message)}"
                if whatsapp:
                    opened = subprocess.run(
                        ["gtk-launch", whatsapp, "whatsapp://send?" + query],
                        start_new_session=True, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL).returncode == 0
                else:
                    opened = open_app("WhatsApp", "https://web.whatsapp.com/send?" + query)
                if opened:
                    console.print(f"{name} ke liye likha: {message}", markup=False)
                    console.print("Sir, parh kar Send aap dabayen.")
                    say("सर, मैसेज लिख दिया है। पढ़ कर सेंड आप दबाएँ।", console, session)
                else:
                    console.print("Sir, WhatsApp nahi khul saka.")
                continue

            web = find_web(text)
            name, url = web if web else (find_app(text), None)
            if name and open_app(name, url):
                console.print(f"Sir, {name} khol diya. Ab kya karun?")
                say(f"सर, मैंने {name} खोल दिया है। अब क्या करूँ?", console, session)
            elif not name and not re.search(OPEN, text.lower()):
                console.print("Soch raha hoon...")
                try:
                    answer = ask(history, text)
                except requests.RequestException as error:
                    console.print(f"Jawab nahi aaya: {error}")
                    continue
                console.print(f"Jarvis: {answer}", markup=False)
                say(answer, console, session)
            else:
                console.print("Sir, ye main nahi khol saka. List: " + ", ".join(APPS))
                say("सर, ये मैं नहीं खोल सका।", console, session)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
