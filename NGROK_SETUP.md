# How to setup Ngrok for Public Access

Since `ngrok` is not installed on your system, please follow these 3 simple steps to get your Public Links working:

### 1. Download Ngrok
- Go to [ngrok.com/download](https://ngrok.com/download)
- Download the **Windows (64-bit)** ZIP file.
- Extract the `ngrok.exe` file and paste it directly into this folder: `C:\Users\pc\Desktop\email\`

### 2. Connect Your Account (One time only)
- Create a free account at [ngrok.com](https://dashboard.ngrok.com/signup)
- Copy your **Authtoken** from the dashboard.
- Run this command in your terminal:
  ```powershell
  .\ngrok config add-authtoken YOUR_TOKEN_HERE
  ```

### 3. Start Public Tunnel
- While your `python main.py` is running, open a **new** terminal and run:
  ```powershell
  .\ngrok http 8000
  ```
- You will see a `Forwarding` link (e.g., `https://a1b2-c3d4.ngrok-free.app`). 
- **Share this link with your client!**

---

### Current Local Test Links:
- Dashboard: [http://localhost:8000/](http://localhost:8000/)
- Stats API: [http://localhost:8000/stats](http://localhost:8000/stats)
- Records API: [http://localhost:8000/records](http://localhost:8000/records)
