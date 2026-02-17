import requests
import wakeonlan
from typing import Optional

class AxonTrigger:
    def __init__(
        self,
        wake_endpoint: str,
        shutdown_endpoint: Optional[str] = None,
        wake_params: Optional[dict] = None
    ):
        """
        Generic IP-based hardware trigger.
        
        Args:
            wake_endpoint: Full URL for wake endpoint (e.g., http://host:port/wake)
            shutdown_endpoint: Full URL for shutdown endpoint (optional, uses wake_endpoint if not set)
            wake_params: Default parameters to send with wake requests
        """
        self.wake_endpoint = wake_endpoint.rstrip("/")
        self.shutdown_endpoint = (shutdown_endpoint or wake_endpoint).rstrip("/")
        self.wake_params = wake_params or {}
    
    def wake(self, os_type: str = None, strategy: str = None, force: bool = False):
        """
        Trigger a wake event via HTTP endpoint.
        
        Args:
            os_type: OS to boot ('windows', 'ubuntu', or custom)
            strategy: Boot strategy ('standard', 'aggressive', etc.)
            force: Override cooldown/safety checks
        """
        params = self.wake_params.copy()
        if os_type:
            params['os'] = os_type
        if strategy:
            params['strategy'] = strategy
        if force:
            params['force'] = 'true'
        
        try:
            print(f"⚡ AXON TRIGGER: Waking node via {self.wake_endpoint}")
            if params:
                print(f"   Params: {params}")
            resp = requests.post(self.wake_endpoint, params=params, timeout=5)
            resp.raise_for_status()
            return True
        except requests.RequestException as e:
            print(f"❌ Failed to trigger wake: {e}")
            return False
    
    def shutdown(self):
        """Trigger a shutdown via HTTP endpoint."""
        try:
            print(f"🔌 AXON TRIGGER: Sending shutdown to {self.shutdown_endpoint}")
            resp = requests.post(self.shutdown_endpoint, timeout=5)
            resp.raise_for_status()
            return True
        except requests.RequestException as e:
            print(f"❌ Failed to trigger shutdown: {e}")
            return False
    
    def wake_on_lan(self, mac_address: str):
        """Legacy WoL fallback."""
        print(f"⚡ AXON TRIGGER: Sending WoL Magic Packet to {mac_address}...")
        wakeonlan.send_magic_packet(mac_address)
