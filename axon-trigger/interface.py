import requests
import wakeonlan
from typing import Optional

class AxonTrigger:
    def __init__(self, sparkplug_url: str):
        self.url = sparkplug_url.rstrip("/")

    def check_health(self) -> bool:
        """Check if Sparkplug hardware is online."""
        try:
            resp = requests.get(f"{self.url}/health", timeout=2)
            return resp.status_code == 200
        except requests.RequestException:
            return False

    def wake(self, os_type: str = None, strategy: str = None, force: bool = False):
        """
        Trigger a wake event via Sparkplug.
        
        Args:
            os_type (str): 'windows' or 'ubuntu'. If None, boots default.
            strategy (str): 'aggressive' for stubborn motherboards.
            force (bool): Override cooldown periods.
        """
        params = {}
        if os_type:
            params['os'] = os_type
        if strategy:
            params['strategy'] = strategy
        if force:
            params['force'] = 'true'

        try:
            print(f"⚡ AXON TRIGGER: Waking node via {self.url} (Params: {params})...")
            resp = requests.post(f"{self.url}/wake", params=params, timeout=5)
            resp.raise_for_status()
            return True
        except requests.RequestException as e:
            print(f"❌ Failed to trigger wake: {e}")
            return False

    def shutdown(self):
        """Trigger a hard shutdown via Sparkplug relay."""
        try:
            print(f"🔌 AXON TRIGGER: Sending Shutdown signal...")
            requests.post(f"{self.url}/shutdown", timeout=5)
            return True
        except requests.RequestException as e:
            print(f"❌ Failed to trigger shutdown: {e}")
            return False

    def wake_on_lan(self, mac_address: str):
        """Legacy WoL fallback."""
        print(f"⚡ AXON TRIGGER: Sending WoL Magic Packet to {mac_address}...")
        wakeonlan.send_magic_packet(mac_address)

if __name__ == "__main__":
    # Example usage
    trigger = AxonTrigger("http://sparkplug.local")
    trigger.wake(os_type="windows", strategy="aggressive")
