"""
SOL SOLUTIONS - Configuration
"""
import os
from dotenv import load_dotenv

load_dotenv()

# API Keys
HELIUS_API_KEY = os.getenv("HELIUS_API_KEY", "")
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_USER_ID = int(os.getenv("TELEGRAM_USER_ID", "0"))
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
ENCRYPTION_KEY = os.getenv("ENCRYPTION_KEY", "")

# Wallet - если задан приватный ключ, используем его
WALLET_PRIVATE_KEY = os.getenv("WALLET_PRIVATE_KEY", "")

# Helius endpoints
HELIUS_RPC_URL = f"https://mainnet.helius-rpc.com/?api-key={HELIUS_API_KEY}"
HELIUS_WS_URL = f"wss://mainnet.helius-rpc.com/?api-key={HELIUS_API_KEY}"

# Jupiter API
JUPITER_QUOTE_URL = "https://quote-api.jup.ag/v6/quote"
JUPITER_SWAP_URL = "https://quote-api.jup.ag/v6/swap"

# DeepSeek API
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_MODEL = "deepseek-chat"

# Solana constants
SOL_MINT = "So11111111111111111111111111111111111111112"
USDC_MINT = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"

# Trading settings
MAX_POSITION_PERCENT = 10  # Максимум 10% депозита на 1 сделку
MAX_OPEN_POSITIONS = 5     # Максимум открытых позиций
DEFAULT_SLIPPAGE_BPS = 100  # 1% slippage
MIN_LIQUIDITY_USD = 10000  # Минимум $10k ликвидности
MIN_SMART_SCORE = 60       # Минимум smart score для копирования

# Wallet scoring thresholds
SCORE_WEIGHTS = {
    "pnl": 0.30,
    "winrate": 0.25,
    "risk_reward": 0.20,
    "timing": 0.15,
    "activity": 0.10
}

# Scam detection patterns
SCAM_PATTERNS = {
    "pump_and_dump": True,
    "wash_trading": True,
    "rug_pull_history": True,
    "dev_wallet_link": True
}

# Database
DB_PATH = os.getenv("DB_PATH", "sol_solutions.db")

# Logging
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
