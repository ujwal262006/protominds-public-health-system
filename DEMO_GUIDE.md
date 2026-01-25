## Demo Overview

This demo focuses on the **live behavior** of the system rather than
repeating conceptual or architectural details already covered in the
README and About section.

The demo highlights:
- Real-time interaction with the citizen interface
- Dynamic alert generation based on user inputs
- Live monitoring through the admin dashboard

---

## Demo Setup & Execution

### Step 1: Initialize Demo Environment

```bash
python setup_demo.py
```
### Step 2: Launch Demo Application

```bash
python start_demo.py
```

---

## Demo Interfaces

- **Citizen Interface:** http://localhost:5000  
- **Admin Dashboard:** http://localhost:5000/admin  

---

## Demo Features (Visible During Execution)

### Citizen Interface

- Rule-based health guidance responses  
- English and Hindi query handling  
- Optional, consent-based location input  
- Immediate feedback based on input patterns  

---

### Admin Dashboard

- Location-wise alert visualization  
- Aggregated user interaction statistics  
- Alert severity indicators  
- Live system activity updates  

---

## Suggested Demo Walkthrough

1. Enter a basic health query in English  
   - Example: `I have fever and cough`

2. Enter a health query in Hindi  
   - Example: `मुझे सिरदर्द है`

3. Submit a query with location enabled

4. Switch to the Admin Dashboard to:
   - Observe generated alerts  
   - Review live statistics  

This walkthrough demonstrates **end-to-end system behavior** within a
short presentation window.

---

## Demo Notes

- The demo uses local storage and simulated data flows  
- All alerts and statistics are generated in real time  
- The environment is optimized for fast, reliable presentations  
