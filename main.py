import os
import discord
from discord.ext import commands
import aiohttp
import asyncio
from dotenv import load_dotenv

# ─────────────── WEB SERVER (สำหรับ UptimeRobot) ───────────────
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading

class WebServer(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Bot is running!")

def run_web_server():
    port = int(os.environ.get("PORT", 8080))
    server = HTTPServer(("0.0.0.0", port), WebServer)
    server.serve_forever()

threading.Thread(target=run_web_server, daemon=True).start()
# ──────────────────────────────────────────────────────────────

# โหลดค่าจาก .env (สำหรับรันในเครื่อง)
load_dotenv()

# ─────────────── CONFIG ───────────────
DISCORD_TOKEN = os.getenv("DISCORD_TOKEN")
APPS_SCRIPT_URL = os.getenv("APPS_SCRIPT_URL")

# ตั้งค่า Intents (ให้บอทอ่านข้อความและรับ Interaction)
intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True

bot = commands.Bot(command_prefix="!", intents=intents)

# ─────────────── ฟังก์ชันสร้างปุ่มตามสถานะ ───────────────
def get_buttons(status, order_id):
    view = discord.ui.View(timeout=None)
    
    if status == "รอตรวจสอบสลิป":
        view.add_item(discord.ui.Button(label="ยืนยันรับเงิน", style=discord.ButtonStyle.success, custom_id=f"approve_{order_id}"))
        view.add_item(discord.ui.Button(label="สลิปไม่ผ่าน", style=discord.ButtonStyle.danger, custom_id=f"reject_{order_id}"))
        view.add_item(discord.ui.Button(label="ยกเลิก", style=discord.ButtonStyle.secondary, custom_id=f"cancel_{order_id}"))
    elif status == "ยืนยันเงินแล้ว":
        view.add_item(discord.ui.Button(label="เริ่มผลิต", style=discord.ButtonStyle.primary, custom_id=f"start_produce_{order_id}"))
        view.add_item(discord.ui.Button(label="จัดส่งแล้ว", style=discord.ButtonStyle.success, custom_id=f"ship_{order_id}"))
        view.add_item(discord.ui.Button(label="ยกเลิก", style=discord.ButtonStyle.danger, custom_id=f"cancel_{order_id}"))
    elif status == "กำลังผลิต":
        view.add_item(discord.ui.Button(label="จัดส่งแล้ว", style=discord.ButtonStyle.success, custom_id=f"ship_{order_id}"))
        view.add_item(discord.ui.Button(label="ยกเลิก", style=discord.ButtonStyle.danger, custom_id=f"cancel_{order_id}"))
    else:
        btn = discord.ui.Button(label="เสร็จสิ้น", style=discord.ButtonStyle.secondary, custom_id=f"done_{order_id}")
        btn.disabled = True
        view.add_item(btn)
        
    return view

# ─────────────── EVENT: บอทออนไลน์ ───────────────
@bot.event
async def on_ready():
    print(f"บอทออนไลน์: {bot.user.name}")
    try:
        synced = await bot.tree.sync()
        print(f"ลงทะเบียน Slash Commands สำเร็จ: {len(synced)} คำสั่ง")
    except Exception as e:
        print(f"ลงทะเบียนไม่สำเร็จ: {e}")

# ─────────────── SLASH COMMANDS ───────────────
@bot.tree.command(name="ping", description="ทดสอบระบบบอท")
async def ping(interaction: discord.Interaction):
    await interaction.response.send_message("Pong!", ephemeral=True)

# ─────────────── EVENT: กดปุ่ม ───────────────
@bot.event
async def on_interaction(interaction: discord.Interaction):
    if interaction.type != discord.InteractionType.component:
        return

    custom_id = interaction.data.get("custom_id", "")
    if custom_id.startswith("done_"):
        await interaction.response.send_message("ออเดอร์นี้เสร็จสิ้นแล้ว", ephemeral=True)
        return

    # แยก action และ orderId
    parts = custom_id.split("_")
    action = parts[0]
    order_id = parts[1]
    if action == "start" and parts[1] == "produce":
        action = "start_produce"
        order_id = parts[2]

    # ตอบกลับทันทีเพื่อไม่ให้ Discord Timeout
    await interaction.response.defer(ephemeral=True)

    # ส่งข้อมูลไปที่ Apps Script
    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(APPS_SCRIPT_URL, json={
                "action": "discord_button_action",
                "orderId": order_id,
                "subAction": action,
                "discordUser": interaction.user.name
            }) as resp:
                result = await resp.json()

        if result.get("status") == "success":
            new_status = result.get("newStatus")
            message = result.get("message")
            
            # อัปเดต Embed เดิม
            original_embed = interaction.message.embeds[0]
            updated_embed = discord.Embed.from_dict(original_embed.to_dict())
            
            # เปลี่ยนสีตามสถานะ
            if new_status in ["ยกเลิก", "สลิปไม่ผ่าน"]:
                updated_embed.color = 0xdc3545
            else:
                updated_embed.color = 0x198754

            # เพิ่มฟิลด์สถานะล่าสุด
            updated_embed.add_field(
                name="สถานะล่าสุด", 
                value=f"{new_status} (โดย {interaction.user.name})", 
                inline=False
            )

            new_view = get_buttons(new_status, order_id)

            try:
                await interaction.message.edit(embed=updated_embed, view=new_view)
            except Exception as e:
                print(f"ไม่สามารถอัปเดตข้อความได้: {e}")

            await interaction.followup.send(message, ephemeral=True)
        else:
            await interaction.followup.send(f"เกิดข้อผิดพลาด: {result.get('message')}", ephemeral=True)
            
    except Exception as e:
        print(f"Fetch Error: {e}")
        await interaction.followup.send("ไม่สามารถเชื่อมต่อกับเซิร์ฟเวอร์หลักได้", ephemeral=True)

# ─────────────── RUN BOT ───────────────
if __name__ == "__main__":
    if not DISCORD_TOKEN:
        print("ไม่พบ DISCORD_TOKEN ใน Environment Variables")
    else:
        bot.run(DISCORD_TOKEN)