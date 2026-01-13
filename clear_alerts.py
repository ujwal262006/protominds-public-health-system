import sqlite3

DATABASE = "health_chatbot.db"

conn = sqlite3.connect(DATABASE)
cursor = conn.cursor()

cursor.execute("DELETE FROM government_alerts")

conn.commit()
conn.close()

print("✅ All government alerts cleared successfully.")
