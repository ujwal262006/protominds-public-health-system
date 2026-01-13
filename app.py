from flask import Flask, request, jsonify, render_template
from flask_cors import CORS
from twilio.twiml.messaging_response import MessagingResponse
import logging
from datetime import datetime, timedelta
import re
import sqlite3
from collections import defaultdict, Counter
from threading import Lock
import json
import os
OUTBREAK_SYMPTOMS = {'fever', 'cough', 'diarrhea', 'vomiting'}


logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

from google import genai

GEMINI_AVAILABLE = False
gemini_client = None

api_key = os.environ.get("GEMINI_API_KEY")

if api_key:
    try:
        gemini_client = genai.Client(api_key=api_key)
        GEMINI_AVAILABLE = True
        logger.info("✅ Gemini AI is ENABLED (new SDK)")
    except Exception as e:
        logger.error(f"❌ Gemini init failed: {e}")


if gemini_client:
    logger.info("✅ Gemini AI is ENABLED and ready")
else:
    logger.warning("⚠️ Gemini AI is DISABLED — running in rule-only mode")

app = Flask(__name__)
CORS(app)


DATABASE = 'health_chatbot.db'
db_lock = Lock()

def html_to_text(html_response):
    """Convert HTML response to plain text for WhatsApp"""
    # Remove HTML tags and convert to plain text
    text = html_response.replace('<strong>', '**').replace('</strong>', '**')
    text = text.replace('<br><br>', '\n\n').replace('<br>', '\n')
    text = re.sub(r'<[^>]+>', '', text)  # Remove any remaining HTML tags
    return text

def init_db():
    conn = sqlite3.connect(DATABASE)
    cursor = conn.cursor()

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS user_interactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_phone TEXT,
            message TEXT,
            response TEXT,
            language TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            location_lat REAL,
            location_lng REAL,
            symptoms TEXT
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS government_alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            alert_type TEXT,
            location TEXT,
            symptoms_count INTEGER,
            severity TEXT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            status TEXT DEFAULT 'ACTIVE'
        )
    """)

    conn.commit()
    conn.close()

init_db()

HEALTH_KNOWLEDGE = {


    'cough': {
        'en': {
            'what': 'Cough is a reflex action to clear mucus or irritants from the airways.',
            'why': 'Usually caused by viral infection, allergy, pollution, or smoking.',
            'normal_level': 'Mild cough lasting up to 1–2 weeks.',
            'warning_level': 'Cough lasting more than 3 weeks, blood in cough, chest pain.',
            'treatment': 'Warm fluids, honey, steam inhalation.',
            'precautions': 'Avoid smoking, dust, and cold air.',
            'doctor_when': 'If cough persists beyond 3 weeks or worsens.'
        },
        'hi': {
            'what': 'खांसी शरीर की वायुमार्ग को साफ करने की प्राकृतिक प्रक्रिया है।',
            'why': 'वायरल संक्रमण, एलर्जी या प्रदूषण के कारण होती है।',
            'normal_level': '1–2 हफ्ते तक हल्की खांसी।',
            'warning_level': '3 हफ्ते से ज्यादा खांसी या खांसी में खून।',
            'treatment': 'गर्म पानी, शहद, भाप लें।',
            'precautions': 'धूम्रपान और धूल से बचें।',
            'doctor_when': '3 हफ्ते से ज्यादा खांसी रहे।'
        }
    },

    'headache': {
        'en': {
            'what': 'Headache is pain or discomfort in the head or neck region.',
            'why': 'Stress, dehydration, lack of sleep, or migraine.',
            'normal_level': 'Occasional mild headache relieved with rest.',
            'warning_level': 'Severe headache with vomiting, vision issues, or fever.',
            'treatment': 'Rest, hydration, paracetamol.',
            'precautions': 'Proper sleep, limit screen time.',
            'doctor_when': 'If headache is severe or frequent.'
        },
        'hi': {
            'what': 'सिरदर्द सिर या गर्दन में दर्द की स्थिति है।',
            'why': 'तनाव, नींद की कमी या माइग्रेन के कारण।',
            'normal_level': 'कभी-कभार हल्का दर्द।',
            'warning_level': 'तेज दर्द, उल्टी या बुखार के साथ।',
            'treatment': 'आराम, पानी, पैरासिटामोल।',
            'precautions': 'नींद पूरी लें।',
            'doctor_when': 'दर्द बार-बार या तेज हो।'
        }
    },

    'sore_throat': {
        'en': {
            'what': 'Sore throat is pain or irritation in the throat.',
            'why': 'Viral infection, cold, or excessive talking.',
            'normal_level': 'Mild pain for 2–3 days.',
            'warning_level': 'Difficulty swallowing, high fever.',
            'treatment': 'Warm salt water gargle, fluids.',
            'precautions': 'Avoid cold drinks.',
            'doctor_when': 'If pain lasts more than 5 days.'
        },
        'hi': {
            'what': 'गले में दर्द या जलन की स्थिति।',
            'why': 'सर्दी या संक्रमण के कारण।',
            'normal_level': '2–3 दिन हल्का दर्द।',
            'warning_level': 'निगलने में दिक्कत या तेज बुखार।',
            'treatment': 'नमक वाले पानी से गरारे।',
            'precautions': 'ठंडा खाने से बचें।',
            'doctor_when': '5 दिन से ज्यादा दर्द हो।'
        }
    },

    'cold': {
        'en': {
            'what': 'Common cold is a viral infection of the nose and throat.',
            'why': 'Caused by viruses due to weather change or low immunity.',
            'normal_level': 'Cold lasting 3–5 days.',
            'warning_level': 'High fever, breathing difficulty.',
            'treatment': 'Rest, warm fluids, steam.',
            'precautions': 'Hand hygiene, avoid cold exposure.',
            'doctor_when': 'If symptoms worsen or last >7 days.'
        },
        'hi': {
            'what': 'जुकाम नाक और गले का वायरल संक्रमण है।',
            'why': 'मौसम बदलाव या कम इम्युनिटी से।',
            'normal_level': '3–5 दिन जुकाम।',
            'warning_level': 'सांस लेने में दिक्कत।',
            'treatment': 'आराम, भाप।',
            'precautions': 'हाथ साफ रखें।',
            'doctor_when': '7 दिन से ज्यादा रहे।'
        }
    },

    'stomach_pain': {
        'en': {
            'what': 'Pain or discomfort in the abdominal area.',
            'why': 'Gas, indigestion, infection, or food issues.',
            'normal_level': 'Mild pain relieved by rest.',
            'warning_level': 'Severe pain, fever, vomiting.',
            'treatment': 'Light food, warm water.',
            'precautions': 'Avoid junk food.',
            'doctor_when': 'If pain is severe or persistent.'
        },
        'hi': {
            'what': 'पेट में दर्द या असहजता।',
            'why': 'गैस या अपच के कारण।',
            'normal_level': 'हल्का दर्द।',
            'warning_level': 'तेज दर्द या उल्टी।',
            'treatment': 'हल्का भोजन।',
            'precautions': 'बाहर का खाना कम करें।',
            'doctor_when': 'दर्द बना रहे।'
        }
    },

    'diarrhea': {
        'en': {
            'what': 'Frequent loose or watery stools.',
            'why': 'Infection or contaminated food/water.',
            'normal_level': '1–2 days with mild weakness.',
            'warning_level': 'Severe dehydration, blood in stool.',
            'treatment': 'ORS, fluids.',
            'precautions': 'Drink clean water.',
            'doctor_when': 'If diarrhea lasts more than 2 days.'
        },
        'hi': {
            'what': 'बार-बार पतले दस्त आना।',
            'why': 'संक्रमण या गंदे पानी से।',
            'normal_level': '1–2 दिन।',
            'warning_level': 'खून या ज्यादा कमजोरी।',
            'treatment': 'ORS घोल।',
            'precautions': 'स्वच्छ पानी पिएं।',
            'doctor_when': '2 दिन से ज्यादा हो।'
        }
    },

    'vomiting': {
        'en': {
            'what': 'Forceful expulsion of stomach contents.',
            'why': 'Food poisoning, infection, acidity.',
            'normal_level': '1–2 episodes.',
            'warning_level': 'Continuous vomiting, dehydration.',
            'treatment': 'Small sips of water.',
            'precautions': 'Avoid stale food.',
            'doctor_when': 'If vomiting persists.'
        },
        'hi': {
            'what': 'उल्टी होना।',
            'why': 'फूड पॉइजनिंग या एसिडिटी।',
            'normal_level': '1–2 बार।',
            'warning_level': 'बार-बार उल्टी।',
            'treatment': 'थोड़ा-थोड़ा पानी।',
            'precautions': 'बासी खाना न खाएं।',
            'doctor_when': 'लगातार उल्टी हो।'
        }
    },

    'vaccination': {
        'en': {
            'what': 'Vaccination protects against serious infectious diseases.',
            'why': 'Builds immunity by preparing the body.',
            'normal_level': 'Mild fever or pain after vaccine.',
            'warning_level': 'Severe allergic reaction.',
            'treatment': 'Paracetamol if mild fever.',
            'precautions': 'Carry ID and vaccination card.',
            'doctor_when': 'If severe reaction occurs.'
        },
        'hi': {
            'what': 'टीकाकरण बीमारियों से सुरक्षा देता है।',
            'why': 'शरीर की रोग प्रतिरोधक क्षमता बढ़ाता है।',
            'normal_level': 'हल्का बुखार।',
            'warning_level': 'एलर्जी रिएक्शन।',
            'treatment': 'पैरासिटामोल।',
            'precautions': 'टीकाकरण कार्ड रखें।',
            'doctor_when': 'तेज रिएक्शन हो।'
        }
    },

    # ---------------- WOMEN'S HEALTH AWARENESS ----------------

    'fever': {
        'en': {
            'what': 'Fever is an increase in body temperature due to infection.',
            'why': 'It happens when the immune system fights viruses or bacteria.',
            'normal_level': 'Up to 100.4°F for 1–2 days.',
            'warning_level': 'Above 102°F, lasting more than 3 days, seizures, confusion.',
            'treatment': 'Rest, fluids, paracetamol only.',
            'precautions': 'Hydration, hygiene.',
            'doctor_when': 'If fever persists >3 days or is very high.'
        },
        'hi': {
            'what': 'बुखार शरीर का तापमान बढ़ना होता है।',
            'why': 'संक्रमण से लड़ने के कारण होता है।',
            'normal_level': '100.4°F तक 1–2 दिन।',
            'warning_level': '102°F से ज्यादा या 3 दिन से अधिक।',
            'treatment': 'आराम, पानी, पैरासिटामोल।',
            'precautions': 'स्वच्छता, पानी पिएं।',
            'doctor_when': '3 दिन से अधिक या तेज बुखार।'
        }
    },

    'heavy_menstrual_bleeding': {
        'en': {
            'what': 'Excessive menstrual bleeding lasting more than 7 days.',
            'why': 'Hormonal imbalance, fibroids, or PCOS.',
            'normal_level': 'Slightly heavy flow for 1–2 cycles.',
            'warning_level': 'Very heavy bleeding, weakness, anemia.',
            'treatment': 'Iron-rich diet, medical supervision.',
            'precautions': 'Track cycles, nutrition.',
            'doctor_when': 'If bleeding affects daily life.'
        },
        'hi': {
            'what': 'बहुत ज्यादा और लंबे समय तक पीरियड्स।',
            'why': 'हार्मोन असंतुलन या अन्य कारण।',
            'normal_level': '1–2 साइकल हल्का ज्यादा।',
            'warning_level': 'कमजोरी या खून की कमी।',
            'treatment': 'आयरन युक्त आहार।',
            'precautions': 'पीरियड ट्रैक करें।',
            'doctor_when': 'दैनिक जीवन प्रभावित हो।'
        }
    },

    'painful_periods': {
        'en': {
            'what': 'Painful menstrual cramps during periods.',
            'why': 'Uterine muscle contractions.',
            'normal_level': 'Mild pain manageable at home.',
            'warning_level': 'Severe pain causing missed work/school.',
            'treatment': 'Warm compress, rest.',
            'precautions': 'Exercise, stress control.',
            'doctor_when': 'Pain is severe or worsening.'
        },
        'hi': {
            'what': 'पीरियड्स में तेज दर्द।',
            'why': 'गर्भाशय की मांसपेशियों का संकुचन।',
            'normal_level': 'हल्का दर्द।',
            'warning_level': 'बहुत तेज दर्द।',
            'treatment': 'गर्म पानी की थैली।',
            'precautions': 'व्यायाम।',
            'doctor_when': 'दर्द असहनीय हो।'
        }
    },

    'pcos': {
        'en': {
            'what': 'Hormonal disorder affecting ovaries.',
            'why': 'Hormonal imbalance and insulin resistance.',
            'normal_level': 'Occasional irregular periods.',
            'warning_level': 'Long-term irregular periods, weight gain.',
            'treatment': 'Lifestyle changes, medical care.',
            'precautions': 'Healthy diet, exercise.',
            'doctor_when': 'Periods irregular >3 months.'
        },
        'hi': {
            'what': 'हार्मोन से जुड़ी समस्या।',
            'why': 'हार्मोन असंतुलन।',
            'normal_level': 'कभी-कभी अनियमित पीरियड।',
            'warning_level': 'लगातार गड़बड़ी।',
            'treatment': 'जीवनशैली सुधार।',
            'precautions': 'व्यायाम, आहार।',
            'doctor_when': '3 महीने से अधिक।'
        }
    },

    'endometriosis': {
        'en': {
            'what': 'Uterine tissue grows outside uterus.',
            'why': 'Hormonal and immune factors.',
            'normal_level': 'Mild cramps.',
            'warning_level': 'Severe pelvic pain, infertility.',
            'treatment': 'Pain management, medical care.',
            'precautions': 'Early awareness.',
            'doctor_when': 'Severe pain or fertility issues.'
        },
        'hi': {
            'what': 'गर्भाशय की परत बाहर बढ़ना।',
            'why': 'हार्मोन कारण।',
            'normal_level': 'हल्का दर्द।',
            'warning_level': 'तेज दर्द।',
            'treatment': 'दर्द नियंत्रण।',
            'precautions': 'जल्दी पहचान।',
            'doctor_when': 'तेज दर्द हो।'
        }
    },

    'thyroid_disorder': {
        'en': {
            'what': 'Thyroid hormone imbalance.',
            'why': 'Autoimmune or hormonal causes.',
            'normal_level': 'Temporary fatigue.',
            'warning_level': 'Weight changes, hair loss.',
            'treatment': 'Medical supervision.',
            'precautions': 'Regular testing.',
            'doctor_when': 'Persistent symptoms.'
        },
        'hi': {
            'what': 'थायरॉइड हार्मोन की समस्या।',
            'why': 'हार्मोन असंतुलन।',
            'normal_level': 'हल्की थकान।',
            'warning_level': 'वजन बदलाव।',
            'treatment': 'डॉक्टर की निगरानी।',
            'precautions': 'जांच।',
            'doctor_when': 'लक्षण बने रहें।'
        }
    },

    'postpartum_depression': {
        'en': {
            'what': 'Depression after childbirth.',
            'why': 'Hormonal changes and stress.',
            'normal_level': 'Short-term mood changes.',
            'warning_level': 'Persistent sadness, hopelessness.',
            'treatment': 'Counseling, support.',
            'precautions': 'Family support.',
            'doctor_when': 'Symptoms last >2 weeks.'
        },
        'hi': {
            'what': 'डिलीवरी के बाद अवसाद।',
            'why': 'हार्मोन बदलाव।',
            'normal_level': 'हल्का मूड बदलाव।',
            'warning_level': 'लगातार उदासी।',
            'treatment': 'काउंसलिंग।',
            'precautions': 'परिवार का सहयोग।',
            'doctor_when': '2 हफ्ते से ज्यादा।'
        }
    },

    'osteoporosis': {
        'en': {
            'what': 'Weakening of bones.',
            'why': 'Low calcium and estrogen.',
            'normal_level': 'No symptoms initially.',
            'warning_level': 'Frequent fractures.',
            'treatment': 'Calcium, vitamin D.',
            'precautions': 'Exercise.',
            'doctor_when': 'Bone pain or fractures.'
        },
        'hi': {
            'what': 'हड्डियों का कमजोर होना।',
            'why': 'कैल्शियम की कमी।',
            'normal_level': 'शुरुआत में लक्षण नहीं।',
            'warning_level': 'फ्रैक्चर।',
            'treatment': 'कैल्शियम।',
            'precautions': 'व्यायाम।',
            'doctor_when': 'हड्डी दर्द।'
        }
    },

    'amenorrhea': {
        'en': {
            'what': 'Absence of menstrual periods.',
            'why': 'Hormonal imbalance, PCOS.',
            'normal_level': 'Temporary delay.',
            'warning_level': 'No periods for 3+ months.',
            'treatment': 'Medical evaluation.',
            'precautions': 'Healthy weight.',
            'doctor_when': 'Periods stop completely.'
        },
        'hi': {
            'what': 'पीरियड्स का बंद हो जाना।',
            'why': 'हार्मोन कारण।',
            'normal_level': 'कभी-कभी देरी।',
            'warning_level': '3 महीने से अधिक।',
            'treatment': 'जांच।',
            'precautions': 'स्वस्थ वजन।',
            'doctor_when': 'पूरी तरह बंद।'
        }
    },
    'pms': {
        'en': {
            'what': 'PMS refers to physical and emotional symptoms before periods.',
            'why': 'Hormonal changes before menstruation.',
            'normal_level': 'Mild mood changes and discomfort.',
            'warning_level': 'Severe mood swings, depression, inability to function.',
            'treatment': 'Balanced diet, rest, exercise.',
            'precautions': 'Reduce caffeine, manage stress.',
            'doctor_when': 'If symptoms severely affect daily life.'
        },
        'hi': {
            'what': 'पीरियड्स से पहले होने वाले शारीरिक और मानसिक लक्षण।',
            'why': 'हार्मोन में बदलाव के कारण।',
            'normal_level': 'हल्की परेशानी।',
            'warning_level': 'बहुत ज्यादा चिड़चिड़ापन या उदासी।',
            'treatment': 'संतुलित आहार और आराम।',
            'precautions': 'तनाव कम करें।',
            'doctor_when': 'दैनिक जीवन प्रभावित हो।'
        }
    },
    'menopause': {
        'en': {
            'what': 'Natural end of menstrual cycles.',
            'why': 'Decline in estrogen with age.',
            'normal_level': 'Occurs between 45–55 years.',
            'warning_level': 'Severe hot flashes, depression.',
            'treatment': 'Lifestyle care, medical guidance.',
            'precautions': 'Balanced diet, exercise.',
            'doctor_when': 'Symptoms affect daily life.'
        },
        'hi': {
            'what': 'पीरियड्स का प्राकृतिक रूप से बंद होना।',
            'why': 'उम्र के साथ हार्मोन कम होना।',
            'normal_level': '45–55 वर्ष।',
            'warning_level': 'तेज लक्षण।',
            'treatment': 'डॉक्टर की सलाह।',
            'precautions': 'स्वस्थ जीवनशैली।',
            'doctor_when': 'लक्षण बढ़ें।'
        }
    }


}



symptom_clusters = defaultdict(list)

class HealthChatbot:
    def detect_language(self, message):
        if re.search(r'[ऀ-ॿ]', message):
            return 'hi'
        return 'en'

    def extract_symptoms(self, message):
        msg = message.lower()
        symptoms = []

        # ---------------- ENGLISH KEYWORDS ----------------

        if any(word in msg for word in ['fever', 'temperature', 'hot', 'burning']):
            symptoms.append('fever')

        if any(word in msg for word in ['cough', 'coughing', 'throat irritation']):
            symptoms.append('cough')

        if any(word in msg for word in ['headache', 'head pain', 'migraine']):
            symptoms.append('headache')

        if any(word in msg for word in ['sore throat', 'throat pain', 'throat infection']):
            symptoms.append('sore_throat')

        if any(word in msg for word in ['cold', 'runny nose', 'sneezing', 'blocked nose']):
            symptoms.append('cold')

        if any(word in msg for word in ['stomach pain', 'abdominal pain', 'gas', 'acidity']):
            symptoms.append('stomach_pain')

        if any(word in msg for word in ['diarrhea', 'loose motion', 'loose motions']):
            symptoms.append('diarrhea')

        if any(word in msg for word in ['vomiting', 'nausea', 'throw up']):
            symptoms.append('vomiting')

        if any(word in msg for word in ['vaccine', 'vaccination', 'immunize']):
            symptoms.append('vaccination')

        # -------- WOMEN'S HEALTH (ENGLISH) --------

        if any(word in msg for word in ['heavy periods', 'heavy bleeding', 'excessive bleeding']):
            symptoms.append('heavy_menstrual_bleeding')

        if any(word in msg for word in ['painful periods', 'period pain', 'menstrual cramps']):
            symptoms.append('painful_periods')

        if any(word in msg for word in ['pms', 'mood swings before periods']):
            symptoms.append('pms')

        if any(word in msg for word in ['pcos', 'irregular periods', 'hormonal imbalance']):
            symptoms.append('pcos')

        if any(word in msg for word in ['menopause', 'hot flashes', 'night sweats']):
            symptoms.append('menopause')

        if any(word in msg for word in ['postpartum depression', 'after delivery sadness']):
            symptoms.append('postpartum_depression')

        if any(word in msg for word in ['thyroid', 'thyroid problem']):
            symptoms.append('thyroid_disorder')

        if any(word in msg for word in ['endometriosis', 'pelvic pain during periods']):
            symptoms.append('endometriosis')

        if any(word in msg for word in ['osteoporosis', 'weak bones']):
            symptoms.append('osteoporosis')

        if any(word in msg for word in ['missed periods', 'no periods', 'amenorrhea']):
            symptoms.append('amenorrhea')

        # ---------------- HINDI KEYWORDS ----------------

        if any(word in msg for word in ['बुखार', 'तेज़ बुखार', 'तापमान']):
            symptoms.append('fever')

        if any(word in msg for word in ['खांसी', 'खाँसी', 'गला']):
            symptoms.append('cough')

        if any(word in msg for word in ['सिरदर्द', 'सर में दर्द', 'सिर दर्द']):
            symptoms.append('headache')

        if any(word in msg for word in ['गले में दर्द', 'गला खराब']):
            symptoms.append('sore_throat')

        if any(word in msg for word in ['जुकाम', 'नाक बहना', 'छींक']):
            symptoms.append('cold')

        if any(word in msg for word in ['पेट दर्द', 'पेट में दर्द', 'एसिडिटी']):
            symptoms.append('stomach_pain')

        if any(word in msg for word in ['दस्त', 'लूज मोशन']):
            symptoms.append('diarrhea')

        if any(word in msg for word in ['उल्टी', 'मतली']):
            symptoms.append('vomiting')

        if any(word in msg for word in ['टीका', 'टीकाकरण', 'वैक्सीन']):
            symptoms.append('vaccination')

        # -------- WOMEN'S HEALTH (HINDI) --------

        if any(word in msg for word in ['ज्यादा ब्लीडिंग', 'बहुत ज्यादा पीरियड']):
            symptoms.append('heavy_menstrual_bleeding')

        if any(word in msg for word in ['पीरियड दर्द', 'मासिक धर्म में दर्द']):
            symptoms.append('painful_periods')

        if any(word in msg for word in ['पीएमएस', 'पीरियड से पहले चिड़चिड़ापन']):
            symptoms.append('pms')

        if any(word in msg for word in ['पीसीओएस', 'अनियमित पीरियड']):
            symptoms.append('pcos')

        if any(word in msg for word in ['मेनोपॉज', 'रजोनिवृत्ति']):
            symptoms.append('menopause')

        if any(word in msg for word in ['डिलीवरी के बाद उदासी', 'प्रसव के बाद तनाव']):
            symptoms.append('postpartum_depression')

        if any(word in msg for word in ['थायरॉइड']):
            symptoms.append('thyroid_disorder')

        if any(word in msg for word in ['एंडोमेट्रियोसिस', 'पेल्विक दर्द']):
            symptoms.append('endometriosis')

        if any(word in msg for word in ['हड्डियां कमजोर']):
            symptoms.append('osteoporosis')

        if any(word in msg for word in ['पीरियड नहीं आना', 'मासिक धर्म बंद']):
            symptoms.append('amenorrhea')

        return list(set(symptoms))

    def process_location_data(self, lat, lng, symptoms, user_phone):
        valid_symptoms = [s for s in symptoms if s in OUTBREAK_SYMPTOMS]

        if lat is None or lng is None or not valid_symptoms:
            return None
        location_key = f"{round(lat, 2)}_{round(lng, 2)}"
        timestamp = datetime.now()

        symptom_clusters[location_key].append({
            'symptoms': valid_symptoms,
            'timestamp': timestamp,
            'user': user_phone
        })

        # Check for outbreak patterns (3+ cases in 24 hours)
        recent_cases = [
            s for s in symptom_clusters[location_key]
            if (timestamp - s['timestamp']).total_seconds() <= 86400
        ]

        unique_users = set(case['user'] for case in recent_cases)

        if len(unique_users) < 3:
            return None


        if len(recent_cases) >= 3:
            symptom_counts = Counter()
            for case in recent_cases:
                for symptom in case['symptoms']:
                    if symptom in OUTBREAK_SYMPTOMS:
                        symptom_counts[symptom] += 1
                    
            alert = {
                'location': location_key,
                'lat': lat,
                'lng': lng,
                'symptoms': dict(symptom_counts),
                'case_count': len(recent_cases),
                'timestamp': timestamp,
                'severity': 'HIGH' if len(recent_cases) >= 5 else 'MEDIUM'
            }
            self.send_government_alert(alert)
            return alert
        return None

    
    def send_government_alert(self, alert):
        with db_lock:
            # 1️⃣ Open DB connection FIRST
            conn = sqlite3.connect(DATABASE)
            cursor = conn.cursor()

            location_str = f"Lat: {alert['lat']:.4f}, Lng: {alert['lng']:.4f}"

            # 2️⃣ Check if ACTIVE alert already exists for this location
            cursor.execute("""
                SELECT id, symptoms_count
                FROM government_alerts
                WHERE location = ? AND status = 'ACTIVE'
                LIMIT 1
            """, (location_str,))

            existing_alert = cursor.fetchone()

            if existing_alert:
                # 3️⃣ UPDATE existing alert
                alert_id, old_count = existing_alert
                new_count = max(old_count, alert['case_count'])

                cursor.execute("""
                    UPDATE government_alerts
                    SET symptoms_count = ?,
                        severity = ?,
                        timestamp = ?
                    WHERE id = ?
                """, (
                    new_count,
                    alert['severity'],
                    datetime.now(),
                    alert_id
                ))

                logger.info(f"🔄 Updated existing alert at {location_str}")

            else:
                # 4️⃣ INSERT new alert
                cursor.execute("""
                    INSERT INTO government_alerts
                    (alert_type, location, symptoms_count, severity, timestamp, status)
                    VALUES (?, ?, ?, ?, ?, 'ACTIVE')
                """, (
                    'OUTBREAK_DETECTED',
                    location_str,
                    alert['case_count'],
                    alert['severity'],
                    datetime.now()
                ))

                logger.info(f"🚨 New alert created at {location_str}")

            # 5️⃣ Commit & close
            conn.commit()
            conn.close()



    def get_health_response(self, message, language='en'):
        symptoms = self.extract_symptoms(message)

        if not symptoms:
            gemini_response = self.gemini_fallback(message, language)
            if gemini_response:
                return "⚠️ AI-generated guidance (non-diagnostic):\n" + gemini_response

            return (
                "Please mention a symptom or disease name clearly."
                if language == 'en'
                else "कृपया कोई लक्षण या बीमारी का नाम लिखें।"
            )

        response_parts = []

        for symptom in symptoms:
            if symptom not in HEALTH_KNOWLEDGE:
                continue

            data = HEALTH_KNOWLEDGE[symptom][language]

            # -------- NEW DISEASE EXPLAINER FORMAT --------
            if 'what' in data:
                response_parts.append(
                    f"<strong>{symptom.replace('_',' ').title()}</strong><br>"
                    f"🩺 <strong>What it is:</strong> {data['what']}<br>"
                    f"❓ <strong>Why it happens:</strong> {data['why']}<br>"
                    f"✅ <strong>Normal level:</strong> {data['normal_level']}<br>"
                    f"⚠️ <strong>Warning signs:</strong> {data['warning_level']}<br>"
                    f"💊 <strong>Care:</strong> {data['treatment']}<br>"
                    f"🛡️ <strong>Precautions:</strong> {data['precautions']}<br>"
                    f"👨‍⚕️ <strong>Consult doctor when:</strong> {data['doctor_when']}<br><br>"
                )

            # -------- OLD SYMPTOM FORMAT (BACKWARD COMPATIBLE) --------
            else:
                response_parts.append(
                    f"<strong>{symptom.replace('_',' ').title()}</strong><br>"
                    f"🔸 Symptoms: {data.get('symptoms','')}<br>"
                    f"💊 Treatment: {data.get('treatment','')}<br>"
                )
                if 'prevention' in data:
                    response_parts.append(f"🛡️ Prevention: {data['prevention']}<br><br>")

        # Emergency footer
        response_parts.append(
            "<br>⚠️ <strong>Important:</strong> This system does NOT diagnose. Call 108 in emergencies."
            if language == 'en'
            else "<br>⚠️ <strong>महत्वपूर्ण:</strong> यह सिस्टम बीमारी का निदान नहीं करता। आपातकाल में 108 पर कॉल करें।"
        )

        return "".join(response_parts)

    

    def gemini_fallback(self, message, language):
        if not GEMINI_AVAILABLE or not gemini_client:
            return None

        logger.info("🤖 Gemini structured fallback triggered")

        try:
            prompt = f"""
            You are Vedura, a conservative public-health assistant for India.

            STRICT RULES:
            - Do NOT diagnose
            - Do NOT prescribe medicines except paracetamol
            - Output MUST be valid JSON
            - No markdown, no explanations

            JSON FORMAT:
            {{
            "what": "",
            "why": "",
            "normal_level": "",
            "warning_level": "",
            "treatment": "",
            "precautions": "",
            "doctor_when": ""
            }}

            User query ({language}): {message}
            """

            response = gemini_client.models.generate_content(
                model="gemini-2.5-flash",
                contents=[{"role": "user", "parts": [{"text": prompt}]}]
            )

            raw_text = response.text.strip()

            start = raw_text.find('{')
            end = raw_text.rfind('}') + 1

            if start == -1 or end == -1:
                return None

            data = json.loads(raw_text[start:end])
            
            REQUIRED_KEYS = {
                "what",
                "why",
                "normal_level",
                "warning_level",
                "treatment",
                "precautions",
                "doctor_when"
            }

            if not REQUIRED_KEYS.issubset(data):
                logger.error("❌ Gemini JSON missing required fields")
                return None


            return (
                f"<strong>AI-based Health Guidance</strong><br>"
                f"🩺 <strong>What it is:</strong> {data['what']}<br>"
                f"❓ <strong>Why it happens:</strong> {data['why']}<br>"
                f"✅ <strong>Normal level:</strong> {data['normal_level']}<br>"
                f"⚠️ <strong>Warning signs:</strong> {data['warning_level']}<br>"
                f"💊 <strong>Care:</strong> {data['treatment']}<br>"
                f"🛡️ <strong>Precautions:</strong> {data['precautions']}<br>"
                f"👨‍⚕️ <strong>Consult doctor when:</strong> {data['doctor_when']}<br>"
            )

        except Exception as e:
            logger.error(f"❌ Gemini structured parsing failed: {e}")
            return None



chatbot = HealthChatbot()

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/admin')
def admin():
    with db_lock:
        conn = sqlite3.connect(DATABASE)
        cursor = conn.cursor()
        
        cursor.execute("SELECT * FROM government_alerts ORDER BY timestamp DESC LIMIT 10")
        alerts = cursor.fetchall()
        
        cursor.execute("""
            SELECT COUNT(*) as total, language, COUNT(DISTINCT user_phone) as unique_users
            FROM user_interactions 
            WHERE date(timestamp) = date('now')
            GROUP BY language
        """)
        stats = cursor.fetchall()
        
        conn.close()
    return render_template('admin.html', alerts=alerts, stats=stats)

@app.route('/whatsapp_webhook', methods=['POST'])
def whatsapp_webhook():
    try:
        # Handle both JSON and form data
        if request.is_json:
            data = request.get_json()
        else:
            data = request.form.to_dict()
            
        logger.info(f"📱 Received webhook: {data}")

        message_body = data.get('Body', '').strip()
        from_number = data.get('From', '').replace('whatsapp:', '')

        if not message_body:
            twilio_resp = MessagingResponse()
            twilio_resp.message("Sorry, I did not receive any message.")
            return str(twilio_resp), 200, {'Content-Type': 'application/xml'}

        language = chatbot.detect_language(message_body)
        lat, lng = None, None

        # Handle location format: "loc:lat:lng:message"
        if message_body.startswith('loc:'):
            parts = message_body.split(':', 3)
            if len(parts) >= 4:
                try:
                    lat = float(parts[1])
                    lng = float(parts[2])
                    message_body = parts[3]
                except ValueError:
                    pass

        response_text = chatbot.get_health_response(message_body, language)
        response_text = html_to_text(response_text)  # Convert HTML to plain text for WhatsApp
        
        symptoms = chatbot.extract_symptoms(message_body)

        # Process location for outbreak detection
        alert = None
        if lat and lng and symptoms:
            alert = chatbot.process_location_data(lat, lng, symptoms, from_number)

        # Save interaction to database
        with db_lock:
            conn = sqlite3.connect(DATABASE)
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO user_interactions
                (user_phone, message, response, language, location_lat, location_lng, symptoms)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                from_number, message_body, response_text, language, 
                lat, lng, ','.join(symptoms) if symptoms else None
            ))
            conn.commit()
            conn.close()

        # Add alert notification to response
        if alert:
            if language == 'hi':
                response_text += f"\n\n📍 **स्थान आधारित अलर्ट:** आपके क्षेत्र में {alert['case_count']} मामले देखे गए हैं। स्वास्थ्य विभाग को सूचित कर दिया गया है।"
            else:
                response_text += f"\n\n📍 **Location Alert:** {alert['case_count']} cases detected in your area. Health authorities have been notified."

        # Create TwiML response for Twilio
        twilio_resp = MessagingResponse()
        twilio_resp.message(response_text)

        logger.info(f"📤 WhatsApp response sent: {response_text[:50]}...")
        
        return str(twilio_resp), 200, {'Content-Type': 'application/xml'}

    except Exception as e:
        logger.error(f"❌ Webhook error: {str(e)}")
        twilio_resp = MessagingResponse()
        twilio_resp.message("Sorry, there was an error processing your request.")
        return str(twilio_resp), 500, {'Content-Type': 'application/xml'}

@app.route('/api/chat', methods=['POST'])
def chat_api():
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'No data provided'}), 400
            
        message = data.get('message', '').strip()
        language = data.get('language', 'en')
        lat = data.get('lat')
        lng = data.get('lng')
        user_id = data.get('user_id', f'web_demo_{datetime.now().strftime("%H%M%S")}')

        if not message:
            return jsonify({'error': 'No message provided'}), 400

        logger.info(f"💬 Processing message: {message} (lang: {language})")

        response = chatbot.get_health_response(message, language)
        symptoms = chatbot.extract_symptoms(message)

        # Process location data for outbreak detection
        alert = None
        if lat and lng and symptoms:
            alert = chatbot.process_location_data(lat, lng, symptoms, user_id)

        # Save interaction to database
        with db_lock:
            conn = sqlite3.connect(DATABASE)
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO user_interactions
                (user_phone, message, response, language, location_lat, location_lng, symptoms)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                user_id, message, response, language, 
                lat, lng, ','.join(symptoms) if symptoms else None
            ))
            conn.commit()
            conn.close()

        logger.info(f"✅ Response generated: {len(response)} chars, Alert: {alert is not None}")

        return jsonify({
            'response': response,
            'language_detected': chatbot.detect_language(message),
            'symptoms_detected': symptoms,
            'alert_generated': alert is not None,
            'alert_details': alert
        }), 200

    except Exception as e:
        logger.error(f"❌ Chat API error: {str(e)}")
        return jsonify({'error': f'Server error: {str(e)}'}), 500

@app.route('/api/alerts')
def get_alerts():
    with db_lock:
        conn = sqlite3.connect(DATABASE)
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM government_alerts ORDER BY timestamp DESC LIMIT 20")
        alerts = cursor.fetchall()
        conn.close()
    
    return jsonify([{
        'id': alert[0],
        'alert_type': alert[1],
        'location': alert[2],
        'symptoms_count': alert[3],
        'severity': alert[4],
        'timestamp': datetime.fromisoformat(alert[5]).strftime("%d %b %Y, %I:%M %p"),
        'status': alert[6]
    } for alert in alerts])

@app.route('/api/stats')
def get_stats():
    with db_lock:
        conn = sqlite3.connect(DATABASE)
        cursor = conn.cursor()

        cursor.execute("SELECT COUNT(*) FROM user_interactions")
        total_interactions = cursor.fetchone()[0] or 0

        cursor.execute("SELECT COUNT(DISTINCT user_phone) FROM user_interactions")
        unique_users = cursor.fetchone()[0] or 0

        cursor.execute("SELECT language, COUNT(*) FROM user_interactions GROUP BY language")
        language_stats = dict(cursor.fetchall())

        cursor.execute("SELECT COUNT(*) FROM government_alerts WHERE date(timestamp) = date('now')")
        today_alerts = cursor.fetchone()[0] or 0

        conn.close()

    return jsonify({
        'total_interactions': total_interactions,
        'unique_users': unique_users,
        'language_distribution': language_stats,
        'today_alerts': today_alerts
    })

if __name__ == '__main__':
    os.makedirs('templates', exist_ok=True)
    os.makedirs('static', exist_ok=True)

    print("=" * 50)
    print("🧠 ProtoMinds – Public Health Support System")
    print("=" * 50)
    print("🔗 Main Demo: http://localhost:5000/")
    print("📊 Admin Dashboard: http://localhost:5000/admin")
    print("🔌 WhatsApp Webhook: http://localhost:5000/whatsapp_webhook")
    print("👥 Team: ProtoMinds")
    print("🚀 Starting server...")
    print("=" * 50)

    app.run(debug=True, host='0.0.0.0', port=5000)
