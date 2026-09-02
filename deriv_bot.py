import os
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, asdict
import requests
from websockets.sync.client import connect
import time

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('deriv_bot.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)


@dataclass
class BotConfig:
    """Bot configuration with recovery loss and lot sizing"""
    api_token: str
    account_id: str
    
    # Lot size configuration
    lot_size: float = 0.35  # Partial margin, not full margin
    
    # Recovery loss configuration
    max_drawdown_percent: float = 10.0  # Max allowed drawdown
    recovery_target_percent: float = 2.0  # Target for recovery
    risk_per_trade: float = 1.0  # Risk per trade as % of balance
    
    # Trading parameters
    min_contract_duration: int = 5  # Minutes
    max_open_positions: int = 5
    
    # Market symbols to trade
    symbols: List[str] = None
    
    def __post_init__(self):
        if self.symbols is None:
            self.symbols = ['R_50', '1HZ50V']  # Default Deriv synthetic indices


@dataclass
class Position:
    """Represents an open trading position"""
    position_id: str
    symbol: str
    entry_price: float
    entry_time: datetime
    lot_size: float
    direction: str  # 'up' or 'down'
    take_profit: Optional[float] = None
    stop_loss: Optional[float] = None
    current_profit_loss: float = 0.0
    status: str = 'open'  # 'open', 'closed', 'pending'


@dataclass
class TradeRecord:
    """Records completed trades for analysis"""
    position_id: str
    symbol: str
    entry_price: float
    exit_price: float
    lot_size: float
    direction: str
    entry_time: datetime
    exit_time: datetime
    profit_loss: float
    profit_loss_percent: float
    duration_minutes: int


class RecoveryLossManager:
    """Manages recovery loss logic and drawdown tracking"""
    
    def __init__(self, config: BotConfig):
        self.config = config
        self.initial_balance: float = 0
        self.current_balance: float = 0
        self.peak_balance: float = 0
        self.max_drawdown: float = 0
        self.current_drawdown: float = 0
        self.recovery_mode: bool = False
        self.trade_history: List[TradeRecord] = []
        
    def update_balance(self, balance: float):
        """Update current balance and calculate drawdown"""
        self.current_balance = balance
        
        if self.initial_balance == 0:
            self.initial_balance = balance
            self.peak_balance = balance
        
        # Update peak balance
        if balance > self.peak_balance:
            self.peak_balance = balance
        
        # Calculate drawdown
        drawdown = ((self.peak_balance - balance) / self.peak_balance) * 100
        self.current_drawdown = drawdown
        
        # Update max drawdown
        if drawdown > self.max_drawdown:
            self.max_drawdown = drawdown
        
        # Check if in recovery mode
        if drawdown >= self.config.max_drawdown_percent:
            self.recovery_mode = True
            logger.warning(f"RECOVERY MODE ACTIVATED: Drawdown {drawdown:.2f}%")
        
        # Exit recovery mode if recovered
        if self.recovery_mode and drawdown < (self.config.max_drawdown_percent * 0.5):
            self.recovery_mode = False
            logger.info(f"RECOVERY MODE DEACTIVATED: Drawdown {drawdown:.2f}%")
        
        return drawdown
    
    def get_lot_size(self) -> float:
        """Calculate lot size based on recovery mode"""
        base_lot = self.config.lot_size
        
        if self.recovery_mode:
            # Reduce lot size during recovery
            return base_lot * 0.5
        
        return base_lot
    
    def get_risk_per_trade(self) -> float:
        """Calculate risk per trade"""
        if self.recovery_mode:
            # Reduce risk during recovery
            return self.config.risk_per_trade * 0.5
        
        return self.config.risk_per_trade
    
    def add_trade(self, trade: TradeRecord):
        """Add completed trade to history"""
        self.trade_history.append(trade)
    
    def get_stats(self) -> Dict:
        """Get recovery and performance statistics"""
        win_trades = sum(1 for t in self.trade_history if t.profit_loss > 0)
        loss_trades = sum(1 for t in self.trade_history if t.profit_loss < 0)
        total_trades = len(self.trade_history)
        total_profit = sum(t.profit_loss for t in self.trade_history)
        
        return {
            'current_balance': self.current_balance,
            'initial_balance': self.initial_balance,
            'peak_balance': self.peak_balance,
            'total_profit': total_profit,
            'current_drawdown': self.current_drawdown,
            'max_drawdown': self.max_drawdown,
            'recovery_mode': self.recovery_mode,
            'total_trades': total_trades,
            'win_trades': win_trades,
            'loss_trades': loss_trades,
            'win_rate': (win_trades / total_trades * 100) if total_trades > 0 else 0,
        }


class DerivBot:
    """Main Deriv trading bot with recovery loss management"""
    
    def __init__(self, config: BotConfig):
        self.config = config
        self.recovery_manager = RecoveryLossManager(config)
        self.positions: Dict[str, Position] = {}
        self.websocket = None
        self.request_id = 1
        self.authenticated = False
        
    def connect(self):
        """Connect to Deriv API"""
        try:
            self.websocket = connect('wss://ws.derivws.com/websockets/v3')
            logger.info("Connected to Deriv WebSocket")
            self._authorize()
            return True
        except Exception as e:
            logger.error(f"Connection failed: {e}")
            return False
    
    def _send_request(self, request: Dict) -> Dict:
        """Send request to Deriv API"""
        request['req_id'] = self.request_id
        self.request_id += 1
        
        try:
            self.websocket.send(json.dumps(request))
            response = json.loads(self.websocket.recv())
            return response
        except Exception as e:
            logger.error(f"Request error: {e}")
            return {}
    
    def _authorize(self):
        """Authorize with API token"""
        request = {
            'authorize': self.config.api_token
        }
        response = self._send_request(request)
        
        if 'authorize' in response:
            self.authenticated = True
            logger.info(f"Authorized: {response['authorize']['loginid']}")
        else:
            logger.error(f"Authorization failed: {response}")
    
    def get_balance(self) -> Optional[float]:
        """Get current account balance"""
        if not self.authenticated:
            return None
        
        request = {'balance': 1, 'subscribe': 1}
        response = self._send_request(request)
        
        if 'balance' in response:
            balance = float(response['balance']['balance'])
            self.recovery_manager.update_balance(balance)
            return balance
        
        return None
    
    def get_market_price(self, symbol: str) -> Optional[float]:
        """Get current market price for symbol"""
        request = {
            'ticks': symbol,
            'subscribe': 1
        }
        response = self._send_request(request)
        
        if 'tick' in response:
            return float(response['tick']['quote'])
        
        return None
    
    def place_contract(self, symbol: str, direction: str, duration: int) -> Optional[str]:
        """Place a binary contract"""
        if len(self.positions) >= self.config.max_open_positions:
            logger.warning("Max open positions reached")
            return None
        
        if self.recovery_manager.recovery_mode:
            logger.info("Trading suspended in recovery mode - reduced position sizing")
        
        lot_size = self.recovery_manager.get_lot_size()
        risk_percent = self.recovery_manager.get_risk_per_trade()
        
        # Calculate stake based on risk management
        balance = self.recovery_manager.current_balance
        stake = (balance * (risk_percent / 100)) * lot_size
        
        request = {
            'buy': 1,
            'contract_type': 'CALL' if direction == 'up' else 'PUT',
            'currency': 'USD',
            'symbol': symbol,
            'duration': duration,
            'duration_unit': 'm',
            'stake': stake,
        }
        
        response = self._send_request(request)
        
        if 'buy' in response:
            contract_id = response['buy']['contract_id']
            entry_price = float(response['buy']['ask_price'])
            
            position = Position(
                position_id=contract_id,
                symbol=symbol,
                entry_price=entry_price,
                entry_time=datetime.now(),
                lot_size=lot_size,
                direction=direction,
                status='open'
            )
            
            self.positions[contract_id] = position
            logger.info(f"Contract placed: {contract_id} | {symbol} | {direction} | Stake: ${stake:.2f}")
            
            return contract_id
        else:
            logger.error(f"Contract placement failed: {response}")
            return None
    
    def check_position_outcome(self, contract_id: str) -> Optional[Dict]:
        """Check if contract is won or lost"""
        request = {
            'portfolio': 1,
        }
        response = self._send_request(request)
        
        if 'portfolio' in response:
            for position_data in response['portfolio']['contracts']:
                if position_data['contract_id'] == contract_id:
                    if position_data.get('is_expired'):
                        return {
                            'status': 'expired',
                            'profit_loss': float(position_data.get('profit', 0)),
                            'exit_price': float(position_data.get('sell_price', 0))
                        }
        
        return None
    
    def close_position(self, contract_id: str) -> bool:
        """Close an open position"""
        request = {
            'sell': contract_id,
            'price': 0,
        }
        response = self._send_request(request)
        
        if 'sell' in response:
            logger.info(f"Position closed: {contract_id}")
            return True
        
        return False
    
    def process_completed_trade(self, contract_id: str, outcome: Dict):
        """Process and record a completed trade"""
        if contract_id not in self.positions:
            return
        
        position = self.positions[contract_id]
        profit_loss = outcome.get('profit_loss', 0)
        
        if position.entry_price > 0:
            profit_loss_percent = (profit_loss / (position.entry_price * position.lot_size)) * 100
        else:
            profit_loss_percent = 0
        
        exit_time = datetime.now()
        duration_minutes = int((exit_time - position.entry_time).total_seconds() / 60)
        
        trade = TradeRecord(
            position_id=contract_id,
            symbol=position.symbol,
            entry_price=position.entry_price,
            exit_price=outcome.get('exit_price', position.entry_price),
            lot_size=position.lot_size,
            direction=position.direction,
            entry_time=position.entry_time,
            exit_time=exit_time,
            profit_loss=profit_loss,
            profit_loss_percent=profit_loss_percent,
            duration_minutes=duration_minutes
        )
        
        self.recovery_manager.add_trade(trade)
        position.status = 'closed'
        
        logger.info(f"Trade completed: {contract_id} | P&L: ${profit_loss:.2f} ({profit_loss_percent:.2f}%)")
    
    def run_trading_cycle(self):
        """Execute one trading cycle"""
        try:
            # Update balance
            balance = self.get_balance()
            if not balance:
                logger.error("Failed to get balance")
                return
            
            # Check existing positions
            for contract_id, position in list(self.positions.items()):
                if position.status == 'open':
                    outcome = self.check_position_outcome(contract_id)
                    if outcome and outcome['status'] == 'expired':
                        self.process_completed_trade(contract_id, outcome)
            
            # Place new trades if conditions are met
            if not self.recovery_manager.recovery_mode or len(self.positions) < 2:
                for symbol in self.config.symbols[:1]:  # Trade one symbol at a time
                    if len(self.positions) < self.config.max_open_positions:
                        direction = 'up' if time.time() % 2 > 1 else 'down'  # Simple strategy
                        self.place_contract(
                            symbol=symbol,
                            direction=direction,
                            duration=self.config.min_contract_duration
                        )
            
            # Log stats every 10 cycles
            if self.request_id % 10 == 0:
                stats = self.recovery_manager.get_stats()
                logger.info(f"Stats: {json.dumps(stats, indent=2)}")
        
        except Exception as e:
            logger.error(f"Trading cycle error: {e}")
    
    def run(self, cycle_interval: int = 60):
        """Main bot loop"""
        if not self.connect():
            return
        
        try:
            logger.info("Bot started")
            while True:
                self.run_trading_cycle()
                time.sleep(cycle_interval)
        
        except KeyboardInterrupt:
            logger.info("Bot stopped by user")
        except Exception as e:
            logger.error(f"Bot error: {e}")
        finally:
            if self.websocket:
                self.websocket.close()
            
            # Print final stats
            stats = self.recovery_manager.get_stats()
            logger.info(f"Final Stats: {json.dumps(stats, indent=2)}")
    
    def get_statistics(self) -> Dict:
        """Get bot statistics"""
        return self.recovery_manager.get_stats()


def main():
    """Main entry point"""
    
    # Configuration
    config = BotConfig(
        api_token=os.getenv('DERIV_API_TOKEN', 'your_api_token_here'),
        account_id=os.getenv('DERIV_ACCOUNT_ID', 'your_account_id'),
        lot_size=0.35,  # Partial margin per contract
        max_drawdown_percent=10.0,
        recovery_target_percent=2.0,
        risk_per_trade=1.0,
        symbols=['R_50', '1HZ50V']
    )
    
    # Create and run bot
    bot = DerivBot(config)
    bot.run(cycle_interval=60)


if __name__ == '__main__':
    main()
