from pyunifi.controller import Controller, APIError
import json
import re
import hassapi as hass
import datetime

class UnifiAPSW(hass.Hass):

    def initialize(self):

        self.username = self.args['user']
        self.password = self.args['pass']
        self.host     = self.args['host']
        self.port     = self.args['port']
        if 'site_id' in self.args:
            self.site_id = self.args['site_id']
        else:
            self.site_id = 'default'
        self.client = self.get_login_client()

        self.log("Unifi AP and Switches Started")
        self.log("Logging in to Unifi Controller")
        if "aps" in self.args:
            self.run_in(self.update_aps, 0)
            self.run_every(self.update_aps, datetime.datetime.now(), 60)
        if "switches" in self.args:
            self.run_in(self.update_switches, 0)
            self.run_every(self.update_switches, datetime.datetime.now(), 60)
        if "gateway_mac" in self.args:
            self.run_in(self.update_health, 0)
            self.run_every(self.update_health, datetime.datetime.now(), 60)
            self.run_in(self.update_wan, 0)
            self.run_every(self.update_wan, datetime.datetime.now(), 60)

        self.listen_event(self.unifi_update_event, "UNIFI_UPDATE")
        self.run_every(self.login_client,  datetime.datetime.now(), 1200)

    def update_sensor(self, entity_id, state=None, **kwargs):
        # AppDaemon drops falsy states (0, 0.0, False) from the request, which
        # Home Assistant rejects with "400 Bad Request". Always send a string.
        if isinstance(state, bool):
            state = "on" if state else "off"
        elif state is None:
            state = "unknown"
        else:
            state = str(state)
        return self.set_state(entity_id, state=state, **kwargs)

    def login_client(self, kwargs):
        self.client = self.get_login_client()

    def get_login_client(self):
        try:
            client = Controller(self.host, self.username, self.password, self.port, 'UDMP-unifiOS', site_id=self.site_id, ssl_verify=False)
        except APIError:
            client = Controller(self.host, self.username, self.password, self.port, 'v6', site_id=self.site_id, ssl_verify=False)
        return client


    def unifi_update_event(self, UNIFI_UPDATE, data, kvargs):
        self.run_in(self.update_aps, 0)
        self.run_in(self.update_switches, 0)

    def update_wan(self, kwards):
        if "gateway_mac" not in self.args:
            return None
        self.log("Updating WAN stats")
        gw = self.client.get_device_stat(self.args["gateway_mac"])
        entity = "sensor.unifi_gw_"
        uplink = gw["uplink"]["ip"]
        latency = gw["uplink"]["latency"]
        self.update_sensor(entity + "uplink_ip", state = uplink, friendly_name = "Uplink IP Address")
        self.update_sensor(entity + "uplink_latency", state = latency, friendly_name = "Uplink Latency", unit_of_measurement = "s")
        wan_stats = {
            "wan_rxp": gw["stat"]["gw"]["wan-rx_packets"],
            "wan_txp": gw["stat"]["gw"]["wan-tx_packets"],
            "wan_rxb": gw["stat"]["gw"]["wan-rx_bytes"],
            "wan_txb": gw["stat"]["gw"]["wan-tx_bytes"],
        }
        for key, value in wan_stats.items():
            self.update_sensor(entity + key, state = value, friendly_name = key.replace("_", " ").title(), unit_of_measurement = key[-1])
            if key[-1] == "b":
                # We have a measurement in bytes, lets add a new one for MB
                bytes = value
                mb_value = round(bytes / 1048576, 2)
                new_name = key.replace("xb","xmb")
                current_state = self.get_state(entity + new_name)
                self.update_sensor(entity + new_name, state = mb_value, friendly_name = new_name.replace("_", " ").title(), unit_of_measurement = "MB")

                if current_state and float(current_state) > 0:
                    # convert bytes/min to megabits/second
                    diff_mb = mb_value - float(current_state)
                    mbps = round(diff_mb * 0.133333, 2)
                    mbps_name = key.replace("xb", "xmbps")
                    self.update_sensor(entity + mbps_name, state=mbps, friendly_name = mbps_name.replace("_", " ").title(), unit_of_measurement = "Mbps")


    def update_aps(self, kwargs):
        self.log("Update APs Started")
        for ap in self.args['aps']:
            entity = "sensor.unifi_" + ap['name'] + "_ap"
            stat = self.client.get_sysinfo()
            devs = self.client.get_device_stat(ap['mac'])
            self.update_sensor(entity + "_ip", state = devs['ip'], friendly_name = ap['name'].title() + " IP Address")
            clients = self.client.get_clients()
            numclients = int(devs['user-wlan-num_sta'])
            self.update_sensor(entity + "_clients", state = numclients, friendly_name = ap['name'].title() + " AP Clients", unit_of_measurement = "Clients")
            numguests = int(devs['guest-wlan-num_sta'])
            self.update_sensor(entity + "_guests", state = numguests, friendly_name = ap['name'].title() + " AP Guests", unit_of_measurement = "Guests")
            score = int(devs['satisfaction'])
            self.update_sensor(entity + "_score", state = score, friendly_name = ap['name'].title() + " AP Score", unit_of_measurement = "%" )
            update = devs['upgradable']
            self.update_sensor("binary_sensor.unifi_" + ap['name'] + "_ap_update", state = update, friendly_name = ap['name'].title() + " AP Update", device_class="update" )
            cpu = float(devs['system-stats']['cpu'])
            self.update_sensor(entity + "_cpu", state = cpu, friendly_name = ap['name'].title() + " AP CPU", unit_of_measurement = "%")
            ram = float(devs['system-stats']['mem'])
            self.update_sensor(entity + "_ram", state = ram, friendly_name = ap['name'].title() + " AP RAM", unit_of_measurement = "%")
            activity = round(devs['uplink']['rx_bytes-r']/125000 + devs['uplink']['tx_bytes-r']/125000,1)
            self.update_sensor(entity + "_activity", state = activity, friendly_name = ap['name'].title() + " AP Activity")
            seconds = devs['uptime']
            days = seconds // 86400
            hours = (seconds - (days * 86400)) // 3600
            minutes = (seconds - (days * 86400) - (hours * 3600)) // 60
            uptime = str(days)+'d '+str(hours)+'h '+str(minutes)+'m'
            self.update_sensor(entity + "_uptime", state = uptime, friendly_name = ap['name'].title() + " AP Uptime")
            wifi0clients = int(devs['radio_table_stats'][0]['user-num_sta'])
            self.update_sensor(entity + "_2_4ghz_clients", state = wifi0clients, friendly_name = ap['name'].title() + " AP 2.4GHz Clients", unit_of_measurement = "Clients")
            wifi1clients = int(devs['radio_table_stats'][1]['user-num_sta'])
            self.update_sensor(entity + "_5ghz_clients", state = wifi1clients, friendly_name = ap['name'].title() + " AP 5GHz Clients", unit_of_measurement = "Clients")
            uplink_type, uplink_speed, uplink_parent = self.get_ap_uplink(devs)
            self.update_sensor(entity + "_uplink_type", state = uplink_type, attributes = {"friendly_name": ap['name'].title() + " AP Uplink Type", "icon": "mdi:lan-connect" if uplink_type == "Wired" else "mdi:wifi"})
            self.update_sensor(entity + "_uplink_speed", state = uplink_speed, attributes = {"friendly_name": ap['name'].title() + " AP Uplink Speed", "unit_of_measurement": "Mbps", "icon": "mdi:speedometer"})
            self.update_sensor(entity + "_uplink_parent", state = uplink_parent, attributes = {"friendly_name": ap['name'].title() + " AP Uplink Parent", "icon": "mdi:family-tree"})
            self.log(entity)
            self.update_sensor(entity, state = numclients, attributes = {"Clients":numclients, "Guests":numguests, "Clients_wifi0":wifi0clients, "Clients_wifi1":wifi1clients, "Score":score, "CPU":str(cpu), "RAM":str(ram), "Uptime":uptime, "Activity":str(activity)+' Mbps', "Update":update, "Uplink_Type":uplink_type, "Uplink_Speed":str(uplink_speed)+' Mbps', "Uplink_Parent":uplink_parent})

    def get_ap_uplink(self, devs):
        # Prefer the live uplink; fall back to last_uplink if the AP is
        # momentarily missing one (e.g. while reconnecting).
        uplink = devs.get('uplink') or {}
        last_uplink = devs.get('last_uplink') or {}
        raw_type = uplink.get('type') or last_uplink.get('type')
        type_names = {"wire": "Wired", "wireless": "Wireless"}
        uplink_type = type_names.get(raw_type, raw_type or "unknown")

        # Wired uplinks report a negotiated link speed in Mbps. Wireless
        # (mesh) uplinks report tx/rx rates in Kbps instead.
        speed = uplink.get('speed')
        if speed is None and uplink.get('tx_rate') is not None:
            speed = round(uplink['tx_rate'] / 1000)
        if speed is None:
            speed = "unknown"

        parent = uplink.get('uplink_device_name') or last_uplink.get('uplink_device_name')
        if not parent:
            parent = uplink.get('uplink_mac') or last_uplink.get('uplink_mac') or "unknown"
        return uplink_type, speed, parent

    def update_switches(self, kwargs):
        self.log("Update Switches Started")
        for switch in self.args['switches']:
            entity = "sensor.unifi_" + switch['name']
            devs = self.client.get_device_stat(switch['mac'])
            model = devs['model']
            self.log('Switch Model: ' + model + " : " + devs['ip'])
            self.update_sensor(entity + "_ip", state = devs['ip'], friendly_name = switch['name'].title() + " IP Address")
            for x in range(len(devs['port_table'])):
                port = devs['port_table'][x]
                port_poe = port['port_poe']
                port_name = port['name']
                if port_poe == True:
                    poe_power = round(float(devs['port_table'][x]['poe_power']), 1)
                    poe_voltage = round(float(devs['port_table'][x]['poe_voltage']))
                    self.log(str(switch['name']) + ' Port ' + str(x+1) + ' ' + str(port_name) + ': ' + str(poe_power) + 'W' + ' ' + str(poe_voltage) + 'V')
                    self.update_sensor(entity + "_port" + str(x+1) + "_power", state = poe_power, attributes = {"friendly_name": port_name, "device_class": "power", "unit_of_measurement": "W", "model": model})
                    self.update_sensor(entity + "_port" + str(x+1) + "_voltage", state = poe_voltage, attributes = {"friendly_name": port_name, "device_class": "voltage", "unit_of_measurement": "V", "model": model})

                port_link_state = "on" if port['up'] == True else "off"
                port_speed = port['speed']
                self.log(str(switch['name']) + ' Port ' + str(x+1) + ' ' + str(port_name) + " is " + str(port_link_state))
                self.update_sensor("binary_" + entity + "_port" + str(x+1) + "_link", state = port_link_state, attributes = {"friendly_name": port_name, "device_class": "connectivity", "model": model})
                self.update_sensor(entity + "_port" + str(x+1) + "_speed", state = port_speed, attributes = {"friendly_name": port_name, "device_class": "connectivity", "unit_of_measurement": "Mbps", "model": model})

    def update_health(self, kwargs):
        if "gateway_mac" not in self.args:
            return None
        self.log("Update Health Started")
        target_mac = self.args["gateway_mac"]
        health = self.client.get_healthinfo()
        wirelessclients = int(health[0]['num_user'])
        wiredclients = int(health[3]['num_user'])
        isp_upload = int(health[2]['xput_up'])
        isp_download = int(health[2]['xput_down'])
        udm_memory = health[1]['gw_system-stats']['mem']
        udm_cpu = health[1]['gw_system-stats']['cpu']
        self.update_sensor("sensor.unifi_gw_num_wireless_clients", state = wirelessclients, attributes = {"friendly_name": "Unifi Wireless Clients", "unit_of_measurement": "Clients", "icon": "mdi:access-point"})
        self.update_sensor("sensor.unifi_gw_num_wired_clients", state = wiredclients, attributes = {"friendly_name": "Unifi Wired Clients", "unit_of_measurement": "Clients", "icon": "mdi:lan-connect"})
        self.update_sensor("sensor.unifi_gw_isp_up", state = isp_upload, attributes = {"friendly_name": "Unifi ISP Upload", "unit_of_measurement": "Mbps", "icon": "mdi:upload"})
        self.update_sensor("sensor.unifi_gw_isp_down", state = isp_download, attributes = {"friendly_name": "Unifi ISP Download", "unit_of_measurement": "Mbps", "icon": "mdi:download"})
        self.update_sensor("sensor.unifi_gw_mem", state = udm_memory, attributes = {"friendly_name": "Unifi Memory", "unit_of_measurement": "%", "icon": "mdi:memory"})
        self.update_sensor("sensor.unifi_gw_cpu", state = udm_cpu, attributes = {"friendly_name": "Unifi CPU", "unit_of_measurement": "%", "icon": "mdi:cpu-64-bit"})
        self.log("Update Health Complete")
