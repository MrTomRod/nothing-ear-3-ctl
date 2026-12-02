import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Gtk from 'gi://Gtk';

import {ExtensionPreferences} from 'resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js';

export default class NothingEar3Preferences extends ExtensionPreferences {
    fillPreferencesWindow(window) {
        const settings = this.getSettings();
        const controllerPath = GLib.build_filenamev([this.path, 'controller.py']);

        const page = new Adw.PreferencesPage({
            title: 'General',
            icon_name: 'audio-headphones-symbolic',
        });
        window.add(page);

        // Device Connection Group
        const connGroup = new Adw.PreferencesGroup({
            title: 'Bluetooth Device',
            description: 'Leave the address blank to automatically detect your connected Nothing Ear (3).',
        });
        page.add(connGroup);

        const addrRow = new Adw.EntryRow({
            title: 'Bluetooth MAC Address',
            text: settings.get_string('device-address'),
        });
        settings.bind('device-address', addrRow, 'text', Gio.SettingsBindFlags.DEFAULT);
        connGroup.add(addrRow);

        const channelRow = new Adw.SpinRow({
            title: 'RFCOMM Channel',
            subtitle: 'Default 15 for fast connection. Set to 0 for dynamic BlueZ SDP lookup.',
            adjustment: new Gtk.Adjustment({
                lower: 0,
                upper: 30,
                step_increment: 1,
                value: settings.get_int('rfcomm-channel'),
            }),
        });
        settings.bind('rfcomm-channel', channelRow, 'value', Gio.SettingsBindFlags.DEFAULT);
        connGroup.add(channelRow);

        // Detected devices helper group
        const detectGroup = new Adw.PreferencesGroup({
            title: 'Paired Nothing Devices',
            description: 'Click a device to pin its MAC address, or clear the field above for auto-detection.',
        });
        page.add(detectGroup);

        const scanRow = new Adw.ActionRow({
            title: 'Scan Paired Devices',
            subtitle: 'Query BlueZ for paired Nothing audio devices',
        });
        const scanBtn = new Gtk.Button({
            label: 'Scan',
            valign: Gtk.Align.CENTER,
        });
        scanRow.add_suffix(scanBtn);
        scanRow.activatable_widget = scanBtn;
        detectGroup.add(scanRow);

        let deviceRows = [];
        const clearDetected = () => {
            for (const row of deviceRows)
                detectGroup.remove(row);
            deviceRows = [];
        };

        const runScan = () => {
            scanBtn.sensitive = false;
            scanBtn.label = 'Scanning…';
            try {
                const proc = Gio.Subprocess.new(
                    ['python3', controllerPath, '--list-devices', '--json'],
                    Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE
                );
                proc.communicate_utf8_async(null, null, (p, res) => {
                    scanBtn.sensitive = true;
                    scanBtn.label = 'Scan';
                    clearDetected();
                    try {
                        const [, out] = p.communicate_utf8_finish(res);
                        const devices = JSON.parse((out || '[]').trim());
                        if (!devices.length) {
                            const empty = new Adw.ActionRow({
                                title: 'No paired Nothing devices found',
                                subtitle: 'Pair your Nothing Ear (3) in GNOME Bluetooth settings first.',
                            });
                            detectGroup.add(empty);
                            deviceRows.push(empty);
                            return;
                        }
                        for (const dev of devices) {
                            const row = new Adw.ActionRow({
                                title: dev.name,
                                subtitle: `${dev.address} • ${dev.connected ? 'Connected' : 'Paired'}`,
                            });
                            const useBtn = new Gtk.Button({
                                label: 'Use',
                                valign: Gtk.Align.CENTER,
                            });
                            useBtn.connect('clicked', () => {
                                settings.set_string('device-address', dev.address);
                            });
                            row.add_suffix(useBtn);
                            row.activatable_widget = useBtn;
                            detectGroup.add(row);
                            deviceRows.push(row);
                        }
                    } catch (e) {
                        const errRow = new Adw.ActionRow({
                            title: 'Scan failed',
                            subtitle: String(e),
                        });
                        detectGroup.add(errRow);
                        deviceRows.push(errRow);
                    }
                });
            } catch (e) {
                scanBtn.sensitive = true;
                scanBtn.label = 'Scan';
            }
        };

        scanBtn.connect('clicked', runScan);
        runScan();

        // Behavior & Appearance Group
        const uiGroup = new Adw.PreferencesGroup({
            title: 'Quick Settings & Top Bar',
        });
        page.add(uiGroup);

        const indicatorRow = new Adw.SwitchRow({
            title: 'Show Top Bar Indicator',
            subtitle: 'Display a headphones icon in the top panel while connected',
        });
        settings.bind('show-panel-indicator', indicatorRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        uiGroup.add(indicatorRow);

        const hideRow = new Adw.SwitchRow({
            title: 'Hide Toggle When Disconnected',
            subtitle: 'Only show the Quick Settings tile while Nothing Ear (3) is connected',
        });
        settings.bind('hide-when-disconnected', hideRow, 'active', Gio.SettingsBindFlags.DEFAULT);
        uiGroup.add(hideRow);

        const pollRow = new Adw.SpinRow({
            title: 'Auto-Refresh Interval (seconds)',
            subtitle: 'Poll battery and status in the background while connected (0 = on menu open only)',
            adjustment: new Gtk.Adjustment({
                lower: 0,
                upper: 600,
                step_increment: 15,
                value: settings.get_int('poll-interval'),
            }),
        });
        settings.bind('poll-interval', pollRow, 'value', Gio.SettingsBindFlags.DEFAULT);
        uiGroup.add(pollRow);
    }
}
