import requests
import wakeonlan

class AxonTrigger:
    def __init__(self, sparkplug_url: str):
        self.url = sparkplug_url

    def wake_node(self, mac_address: str, node_id: str = None):
        """
        Abstracts the physical act of waking a machine.
        1. Sends a standard Magic Packet (WoL).
        2. Optionally calls a Sparkplug API if a node_id is provided.
        """
        # 1. Standard WoL (Hardware level)
        print(f"⚡ AXON TRIGGER: Sending WoL Magic Packet to {mac_address}...")
        wakeonlan.send_magic_packet(mac_address)
        
        # 2. Sparkplug Trigger (Infrastructure level - e.g. ESP32 relay)
        if node_id:
            print(f"⚡ AXON TRIGGER: Calling Sparkplug API for {node_id}...")
            try:
                requests.post(f"{self.url}/wake", json={"target": node_id}, timeout=2)
            except requests.RequestException as e:
                print(f"Warning: Failed to reach Sparkplug at {self.url}: {e}")

if __name__ == "__main__":
    # Example usage
    trigger = AxonTrigger("http://localhost:5000")
    trigger.wake_node("00:11:22:33:44:55", node_id="pc-heavy")
