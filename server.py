import asyncio
import json
import logging
import os
import websockets

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)

MAIN_PORT = int(os.environ.get("PORT", 3000))
POINTER_PORT = 3001

# Stato interno simulato della TV
tv_state = {
    "power": True,
    "volume": 20,
    "muted": False,
    "current_appId": "com.webos.app.hdmi1",
    "current_channel": {
        "channelId": "1_1_1",
        "channelNumber": "1",
        "channelName": "Rai 1 HD"
    }
}

INPUT_DEVICES = [
    {
        "id": "com.webos.app.livetv",
        "label": "Live TV",
        "port": 0,
        "appId": "com.webos.app.livetv",
        "icon": "http://127.0.0.1:3000/resources/livetv.png",
        "modified": False,
        "subList": [],
        "totalCount": 1,
        "connected": True,
        "favorite": False
    },
    {
        "id": "com.webos.app.hdmi1",
        "label": "HDMI 1",
        "port": 1,
        "appId": "com.webos.app.hdmi1",
        "icon": "http://127.0.0.1:3000/resources/hdmi1.png",
        "modified": False,
        "subList": [],
        "totalCount": 1,
        "connected": True,
        "favorite": False
    },
    {
        "id": "com.webos.app.hdmi2",
        "label": "HDMI 2",
        "port": 2,
        "appId": "com.webos.app.hdmi2",
        "icon": "http://127.0.0.1:3000/resources/hdmi2.png",
        "modified": False,
        "subList": [],
        "totalCount": 1,
        "connected": True,
        "favorite": False
    }
]

LAUNCH_POINTS = [
    {"id": "com.webos.app.livetv", "title": "Live TV", "launchPointId": "com.webos.app.livetv_default"},
    {"id": "com.webos.app.hdmi1", "title": "HDMI 1", "launchPointId": "com.webos.app.hdmi1_default"},
    {"id": "com.webos.app.hdmi2", "title": "HDMI 2", "launchPointId": "com.webos.app.hdmi2_default"},
    {"id": "netflix", "title": "Netflix", "launchPointId": "netflix_default"},
    {"id": "youtube", "title": "YouTube", "launchPointId": "youtube_default"}
]

# Set per le sottoscrizioni attive
app_subscribers = set()
volume_subscribers = set()
mute_subscribers = set()

async def notify_app_subscribers():
    if not app_subscribers:
        return
    msg = json.dumps({
        "type": "response",
        "payload": {"appId": tv_state["current_appId"], "returnValue": True}
    })
    await asyncio.gather(*[c.send(msg) for c in app_subscribers], return_exceptions=True)

async def notify_audio_subscribers():
    vol_msg = json.dumps({"type": "response", "payload": {"volume": tv_state["volume"], "returnValue": True}})
    mute_msg = json.dumps({"type": "response", "payload": {"mute": tv_state["muted"], "returnValue": True}})
    tasks = [c.send(vol_msg) for c in volume_subscribers] + [c.send(mute_msg) for c in mute_subscribers]
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)

# -------------------------------------------------------------
# 1. CANALE POINTER (PORTA 3001) - TASTI TELECOMANDO RAW
# -------------------------------------------------------------
async def handle_pointer_client(websocket):
    client_ip = websocket.remote_address[0] if websocket.remote_address else "unknown"
    logging.info(f"🎮 Telecomando connesso su Socket Pointer da {client_ip}")

    try:
        async for raw_message in websocket:
            if isinstance(raw_message, str):
                lines = raw_message.strip().split("\n")
                msg_dict = {}
                for line in lines:
                    if ":" in line:
                        k, v = line.split(":", 1)
                        msg_dict[k.strip()] = v.strip()

                msg_type = msg_dict.get("type")

                if msg_type == "button":
                    btn = msg_dict.get("name", "UNKNOWN")
                    logging.info(f"🕹️ [TELECOMANDO - TASTO PREMUTO] >>> {btn} <<<")

                    # Esecuzione logica interna in base al tasto premuto
                    if btn == "VOLUMEUP":
                        tv_state["volume"] = min(100, tv_state["volume"] + 1)
                        asyncio.create_task(notify_audio_subscribers())
                    elif btn == "VOLUMEDOWN":
                        tv_state["volume"] = max(0, tv_state["volume"] - 1)
                        asyncio.create_task(notify_audio_subscribers())
                    elif btn == "MUTE":
                        tv_state["muted"] = not tv_state["muted"]
                        asyncio.create_task(notify_audio_subscribers())
                    elif btn == "HOME":
                        logging.info("🏠 Menu Home aperto")
                    elif btn == "MENU":
                        logging.info("⚙️ Menu Impostazioni aperto")
                    elif btn in ["UP", "DOWN", "LEFT", "RIGHT"]:
                        logging.info(f"🧭 Navigazione: Freccia {btn}")
                    elif btn == "ENTER":
                        logging.info("✅ Tasto OK/Invio confermato")
                    elif btn == "BACK":
                        logging.info("↩️ Tasto Indietro (Back)")

                elif msg_type == "click":
                    logging.info("🖱️ [MOUSE] Click virtuale")
                elif msg_type == "move":
                    dx = msg_dict.get("dx")
                    dy = msg_dict.get("dy")
                    logging.debug(f"🖱️ [MOUSE MOVE] dx: {dx}, dy: {dy}")
                elif msg_type == "scroll":
                    dx = msg_dict.get("dx")
                    dy = msg_dict.get("dy")
                    logging.debug(f"🖱️ [MOUSE SCROLL] dx: {dx}, dy: {dy}")

    except websockets.exceptions.ConnectionClosed:
        pass
    finally:
        logging.info("🔴 Connessione Telecomando (Pointer) chiusa.")

# -------------------------------------------------------------
# 2. CANALE PRINCIPALE SSAP/JSON (PORTA 3000)
# -------------------------------------------------------------
async def handle_main_client(websocket):
    client_ip = websocket.remote_address[0] if websocket.remote_address else "unknown"
    logging.info(f"🟢 Client connesso al socket principale da {client_ip}")

    try:
        async for raw_message in websocket:
            try:
                data = json.loads(raw_message)
            except json.JSONDecodeError:
                continue

            msg_type = data.get("type")
            msg_id = data.get("id", "0")
            uri = data.get("uri", "")
            payload = data.get("payload", {})

            # A. Handshake & Pairing
            if msg_type == "register":
                client_key = payload.get("client-key")
                if not client_key:
                    # Invia prompt iniziale come farebbe una TV reale
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {"pairingType": "PROMPT", "returnValue": True}
                    }))
                    await asyncio.sleep(0.05)

                # Rilascio della client-key di pairing
                await websocket.send(json.dumps({
                    "id": msg_id,
                    "type": "registered",
                    "payload": {"client-key": "mock_client_key_12345"}
                }))

            # B. Richieste dirette (Request)
            elif msg_type == "request":
                # 1. Endpoint puntatore telecomando (restituisce porta 3001)
                if "getPointerInput" in uri:
                    sock_url = f"ws://127.0.0.1:{POINTER_PORT}/"
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {"socketPath": sock_url, "returnValue": True}
                    }))

                # 2. Info Sistema e Software (indispensabili per aiopylgtv)
                elif "getSystemInfo" in uri:
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {
                            "modelName": "OLED55C8PLA",
                            "serialNumber": "MOCK-SERIAL-001",
                            "returnValue": True
                        }
                    }))
                elif "getSoftwareInfo" in uri:
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {
                            "major_ver": "05",
                            "minor_ver": "80.55",
                            "returnValue": True
                        }
                    }))

                # 3. App e Sorgenti Ingressi
                elif "getForegroundAppInfo" in uri:
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {
                            "appId": tv_state["current_appId"],
                            "returnValue": True,
                            "windowId": "",
                            "processId": ""
                        }
                    }))
                elif "getApps" in uri or "listLaunchPoints" in uri:
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {"launchPoints": LAUNCH_POINTS, "returnValue": True}
                    }))
                elif "getExternalInputList" in uri:
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {"devices": INPUT_DEVICES, "returnValue": True}
                    }))
                elif "switchInput" in uri or "launch" in uri:
                    target = payload.get("inputId") or payload.get("id")
                    if target:
                        tv_state["current_appId"] = target
                        logging.info(f"🔄 Commutazione sorgente attiva su: {target}")
                        asyncio.create_task(notify_app_subscribers())
                    await websocket.send(json.dumps({"id": msg_id, "type": "response", "payload": {"returnValue": True}}))

                # 4. Audio e Volume
                elif "getStatus" in uri:
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {
                            "scenario": "mastervolume_tv_speaker",
                            "volume": tv_state["volume"],
                            "mute": tv_state["muted"],
                            "volumeStatus": {
                                "soundOutput": "tv_speaker",
                                "volume": tv_state["volume"],
                                "muteStatus": tv_state["muted"],
                                "maxVolume": 100
                            },
                            "returnValue": True
                        }
                    }))
                elif "getVolume" in uri:
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {"volume": tv_state["volume"], "returnValue": True}
                    }))
                elif "setVolume" in uri:
                    tv_state["volume"] = payload.get("volume", tv_state["volume"])
                    asyncio.create_task(notify_audio_subscribers())
                    await websocket.send(json.dumps({"id": msg_id, "type": "response", "payload": {"returnValue": True}}))
                elif "volumeUp" in uri:
                    tv_state["volume"] = min(100, tv_state["volume"] + 1)
                    asyncio.create_task(notify_audio_subscribers())
                    await websocket.send(json.dumps({"id": msg_id, "type": "response", "payload": {"returnValue": True}}))
                elif "volumeDown" in uri:
                    tv_state["volume"] = max(0, tv_state["volume"] - 1)
                    asyncio.create_task(notify_audio_subscribers())
                    await websocket.send(json.dumps({"id": msg_id, "type": "response", "payload": {"returnValue": True}}))
                elif "setMute" in uri:
                    tv_state["muted"] = payload.get("mute", not tv_state["muted"])
                    asyncio.create_task(notify_audio_subscribers())
                    await websocket.send(json.dumps({"id": msg_id, "type": "response", "payload": {"returnValue": True}}))

                # 5. Media Control e Funzioni Ausiliarie
                elif "power/turnOff" in uri:
                    logging.info("🔌 Ricevuto comando Spegnimento (Power Off)")
                    tv_state["power"] = False
                    await websocket.send(json.dumps({"id": msg_id, "type": "response", "payload": {"returnValue": True}}))
                elif "system.notifications/createToast" in uri:
                    logging.info(f"💬 Toast a schermo: {payload.get('message')}")
                    await websocket.send(json.dumps({"id": msg_id, "type": "response", "payload": {"returnValue": True}}))
                else:
                    logging.info(f"Comando generico ricevuto su URI: {uri}")
                    await websocket.send(json.dumps({"id": msg_id, "type": "response", "payload": {"returnValue": True}}))

            # C. Sottoscrizioni (Subscribe)
            elif msg_type == "subscribe":
                if "getForegroundAppInfo" in uri:
                    app_subscribers.add(websocket)
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {"appId": tv_state["current_appId"], "subscribed": True, "returnValue": True}
                    }))
                elif "getVolume" in uri:
                    volume_subscribers.add(websocket)
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {"volume": tv_state["volume"], "subscribed": True, "returnValue": True}
                    }))
                elif "getStatus" in uri:
                    mute_subscribers.add(websocket)
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {"mute": tv_state["muted"], "subscribed": True, "returnValue": True}
                    }))
                elif "getExternalInputList" in uri:
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {"devices": INPUT_DEVICES, "subscribed": True, "returnValue": True}
                    }))
                elif "getApps" in uri or "listLaunchPoints" in uri:
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {"launchPoints": LAUNCH_POINTS, "subscribed": True, "returnValue": True}
                    }))
                else:
                    await websocket.send(json.dumps({
                        "id": msg_id,
                        "type": "response",
                        "payload": {"subscribed": True, "returnValue": True}
                    }))

    except websockets.exceptions.ConnectionClosed:
        pass
    finally:
        app_subscribers.discard(websocket)
        volume_subscribers.discard(websocket)
        mute_subscribers.discard(websocket)
        logging.info(f"🔴 Connessione socket principale chiusa da {client_ip}")

# -------------------------------------------------------------
# AVVIO SIMULTANEO DEI DUE SERVER WEBSOCKET
# -------------------------------------------------------------
async def main():
    logging.info(f"🚀 Mock webOS attivo:")
    logging.info(f"   -> Socket Principale SSAP su porta {MAIN_PORT}")
    logging.info(f"   -> Socket Telecomando Pointer su porta {POINTER_PORT}")
    server_main = await websockets.serve(handle_main_client, "0.0.0.0", MAIN_PORT)
    server_pointer = await websockets.serve(handle_pointer_client, "0.0.0.0", POINTER_PORT)
    await asyncio.gather(server_main.wait_closed(), server_pointer.wait_closed())

if __name__ == "__main__":
    asyncio.run(main())