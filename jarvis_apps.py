"""Jarvis app opener: opens ONLY the things listed in APPS. Nothing else."""
import os
import re
import shutil
import subprocess
from urllib.parse import quote_plus

HOME = os.path.expanduser("~")

# name: (words to listen for, command). Order matters: "files" stays last.
APPS = {
    "WhatsApp": (r"whats ?app|what's app|واٹس ?ایپ|व्हाट्सएप", ["xdg-open", "https://web.whatsapp.com"]),
    "Documents": (r"documents?|ڈاکومنٹ|ڈاکیومنٹ|डॉक्यूमेंट", ["xdg-open", HOME + "/Documents"]),
    "Downloads": (r"downloads?|ڈاؤن ?لوڈ|डाउनलोड", ["xdg-open", HOME + "/Downloads"]),
    "Chrome": (r"chrome|کروم|क्रोम", ["google-chrome"]),
    "Terminal": (r"terminal|ٹرمینل|टर्मिनल", ["gnome-terminal"]),
    "Files": (r"files?|فائل|फाइल", ["xdg-open", HOME]),
}
OPEN = r"\b(open|khol\w*)\b|کھول|खोल"
NO = r"\b(don't|do not|not|nahi|nahin|mat)\b|نہیں|مت |नहीं|मत "


SEARCH = r"\bsearch\b|سرچ|सर्च"
YOUTUBE = r"you ?tube|یوٹیوب|यूट्यूब"
FILLER = r"\b(jarvis|hey|please|open|chrome|google|youtube|you tube|and|then|search|for|on|in|kholo|karo)\b"


def find_web(text):
    """Return (label, url) for a YouTube or search request, else None."""
    t = text.lower().strip(" .!?")
    youtube = re.search(YOUTUBE, t)
    search = re.search(SEARCH, t)
    if re.search(NO, t) or not (search or (youtube and re.search(OPEN, t))):
        return None
    words = " ".join(re.sub(FILLER + "|" + YOUTUBE + r"|[,.!?]", " ", t).split()) if search else ""
    if youtube:
        url = "https://www.youtube.com"
        if words:
            url += "/results?search_query=" + quote_plus(words)
        return "YouTube", url
    url = "https://www.google.com"
    if words:
        url += "/search?q=" + quote_plus(words)
    return "Google", url


def find_app(text):
    t = text.lower()
    if not re.search(OPEN, t) or re.search(NO, t):
        return None
    for name, (words, _) in APPS.items():
        if re.search(words, t):
            return name
    return None


def open_app(name, url=None):
    command = ["google-chrome", url] if url else APPS[name][1]
    if not shutil.which(command[0]):
        return False
    subprocess.Popen(command, start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True


def main():
    from rich.console import Console
    from openjarvis.cli._voice_chat import VOICE_EXIT, VoiceSession, read_voice_input, speak
    from openjarvis.core.config import load_config

    console = Console()
    session = VoiceSession(load_config())
    session.warm_up()
    console.print("Bolo ya likho, jaise: open documents. Band karne ke liye: quit")

    while True:
        text = read_voice_input(console, session)
        if text is VOICE_EXIT or (text and text.lower().strip(" ./") in ("quit", "exit")):
            break
        if not text:
            continue
        web = find_web(text)
        name, url = web if web else (find_app(text), None)
        if name and open_app(name, url):
            console.print(f"Sir, {name} khol diya. Ab kya karun?")
            speak(f"सर, मैंने {name} खोल दिया है। अब क्या करूँ?", console, session)
        else:
            console.print("Sir, ye main nahi khol saka. List: " + ", ".join(APPS))
            speak("सर, ये मैं नहीं खोल सका।", console, session)


if __name__ == "__main__":
    main()
