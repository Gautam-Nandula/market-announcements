import os
import json
import io
import requests
from datetime import datetime

# Auto-install pypdf if not present
try:
    import pypdf
except ImportError:
    os.system("pip install pypdf")
    import pypdf

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
CHAT_ID = os.environ.get("CHAT_ID")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
SEEN_FILE = "seen_announcements.json"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://www.bseindia.com",
    "Referer": "https://www.bseindia.com/"
}

def load_seen():
    if os.path.exists(SEEN_FILE):
        try:
            with open(SEEN_FILE, "r") as f:
                return set(json.load(f))
        except Exception:
            return set()
    return set()

def save_seen(seen_ids):
    with open(SEEN_FILE, "w") as f:
        json.dump(list(seen_ids), f)

def send_telegram(message):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        print("TELEGRAM_TOKEN or CHAT_ID missing.")
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHAT_ID,
        "text": message,
        "parse_mode": "Markdown",
        "disable_web_page_preview": False
    }
    try:
        res = requests.post(url, json=payload, timeout=10)
        if res.status_code != 200:
            print(f"Telegram API Error ({res.status_code}): {res.text}")
    except Exception as e:
        print(f"Failed to send Telegram message: {e}")

def extract_pdf_text(pdf_url, session):
    """Downloads PDF from BSE and extracts first 3 pages of text."""
    try:
        res = session.get(pdf_url, headers=HEADERS, timeout=15)
        if res.status_code == 200:
            reader = pypdf.PdfReader(io.BytesIO(res.content))
            extracted = []
            for i in range(min(3, len(reader.pages))):
                text = reader.pages[i].extract_text()
                if text:
                    extracted.append(text)
            return "\n".join(extracted)[:3000] # Limit text length for API
    except Exception as e:
        print(f"Error reading PDF {pdf_url}: {e}")
    return ""

def summarize_with_ai(company, headline, category, pdf_text):
    """Uses Gemini API to classify urgency and summarize key financial/business impact."""
    if not GEMINI_API_KEY:
        return "*Urgency:* ⚡ STANDARD\n\n*Key Highlights:*\n• PDF attachment linked below for full review."

    prompt = f"""
    Analyze this BSE stock market filing and extract key insights:
    Company: {company}
    Category: {category}
    Headline: {headline}
    Filing Document Text (Extract): {pdf_text if pdf_text else 'No PDF text available'}

    Format your output strictly in Markdown as follows:
    *Urgency:* [Choose one: 🚨 HIGH PRIORITY | ⚡ MEDIUM | ℹ️ ROUTINE]

    *AI Key Highlights:*
    • Bullet 1 (Core event or financial metric YoY/QoQ if available)
    • Bullet 2 (Strategic or operational impact)
    • Bullet 3 (Actionable takeaway for investors)
    """

    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={GEMINI_API_KEY}"
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    
    try:
        res = requests.post(url, json=payload, timeout=15)
        if res.status_code == 200:
            return res.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception as e:
        print(f"Gemini API Call Failed: {e}")
    
    return "*Urgency:* ⚡ STANDARD\n\n*Key Highlights:*\n• Automated filing alert generated."

def fetch_data(url, session):
    try:
        res = session.get(url, headers=HEADERS, timeout=15)
        if res.status_code == 200 and res.text.strip().startswith("{"):
            return res.json()
        return None
    except Exception as e:
        print(f"Error fetching {url}: {e}")
        return None

def fetch_bse_announcements():
    session = requests.Session()
    try:
        session.get("https://www.bseindia.com", headers=HEADERS, timeout=10)
    except Exception as e:
        print(f"Failed session warmup: {e}")

    today = datetime.now().strftime("%Y%m%d")
    url = f"https://api.bseindia.com/BseIndiaAPI/api/AnnList/w?pageno=1&strCat=-1&strPrevDate={today}&strScrip=&strSearch=P&strToDate={today}"
    
    data = fetch_data(url, session)
    announcements = data.get("Table", []) if data else []
    
    if not announcements:
        fallback_url = "https://api.bseindia.com/BseIndiaAPI/api/AnnList/w?pageno=1&strCat=-1&strPrevDate=&strScrip=&strSearch=P&strToDate="
        data = fetch_data(fallback_url, session)
        announcements = data.get("Table", []) if data else []
        
    if not announcements:
        print("No announcements found on BSE.")
        return

    seen_ids = load_seen()
    new_seen = set(seen_ids)
    
    for item in reversed(announcements[:5]):
        news_id = str(item.get("NEWSID"))
        if news_id in seen_ids:
            continue
            
        company = item.get("SLONGNAME", "Unknown Company")
        category = item.get("CATEGORYNAME", "General")
        headline = item.get("NEWSSUB", "No Subject")
        pdf_attachment = item.get("ATTACHMENTNAME", "")
        
        pdf_url = f"https://www.bseindia.com/xml-data/corpfiling/AttachLive/{pdf_attachment}" if pdf_attachment else "N/A"
        
        # Extract text from PDF if available
        pdf_text = extract_pdf_text(pdf_url, session) if pdf_attachment else ""
        
        # Run AI analysis
        ai_summary = summarize_with_ai(company, headline, category, pdf_text)
        
        msg = (
            f"🏢 *{company}*\n"
            f"🏷️ *Category:* {category}\n"
            f"📝 *Headline:* {headline}\n\n"
            f"{ai_summary}\n\n"
            f"📄 [View Full PDF Filing]({pdf_url})"
        )
        
        send_telegram(msg)
        new_seen.add(news_id)
        
    save_seen(new_seen)

if __name__ == "__main__":
    fetch_bse_announcements()
