import GLib from 'gi://GLib';
import Gio from 'gi://Gio';
import GObject from 'gi://GObject';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import * as QuickSettings from 'resource:///org/gnome/shell/ui/quickSettings.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const ANC_MODES = [
    {id: 'high', label: 'ANC High', shortLabel: 'High', icon: 'audio-volume-high-symbolic'},
    {id: 'mid', label: 'ANC Mid', shortLabel: 'Mid', icon: 'audio-volume-medium-symbolic'},
    {id: 'low', label: 'ANC Low', shortLabel: 'Low', icon: 'audio-volume-low-symbolic'},
    {id: 'adaptive', label: 'Adaptive', shortLabel: 'Adaptive', icon: 'weather-clear-symbolic'},
    {id: 'transparency', label: 'Transparency', shortLabel: 'Transparency', icon: 'audio-input-microphone-symbolic'},
    {id: 'off', label: 'Off', shortLabel: 'Off', icon: 'audio-volume-muted-symbolic'},
];

const EQ_PRESETS = [
    {id: 'balanced', label: 'Balanced'},
    {id: 'voice', label: 'Voice'},
    {id: 'treble', label: 'More Treble'},
    {id: 'bass', label: 'More Bass'},
    {id: 'custom', label: 'Custom'},
    {id: 'advanced', label: 'Advanced'},
];

const BASS_OPTIONS = [
    {id: 'off', label: 'Off'},
    {id: '1', label: 'Level 1'},
    {id: '2', label: 'Level 2'},
    {id: '3', label: 'Level 3'},
    {id: '4', label: 'Level 4'},
    {id: '5', label: 'Level 5'},
];

const MIC_MODES = [
    {id: 'natural', label: 'Natural'},
    {id: 'voice-focus', label: 'Voice Focus'},
];

const NothingEar3Toggle = GObject.registerClass({
    GTypeName: 'NothingEar3Toggle',
}, class NothingEar3Toggle extends QuickSettings.QuickMenuToggle {
    _init(extension, settings, onStateChanged) {
        super._init({
            title: 'Nothing Ear (3)',
            subtitle: 'Checking…',
            iconName: 'audio-headphones-symbolic',
            toggleMode: true,
        });

        this._extension = extension;
        this._settings = settings;
        this._onStateChanged = onStateChanged;
        this._controllerPath = GLib.build_filenamev([extension.path, 'controller.py']);

        this._state = null;
        this._lastActiveAnc = 'adaptive';
        this._updatingUI = false;
        this._busy = false;
        this._pendingArgs = null;
        this._destroyed = false;
        this._cancellable = new Gio.Cancellable();

        this._ancItems = new Map();
        this._eqItems = new Map();
        this._bassItems = new Map();
        this._spatialItems = new Map();
        this._micModeItems = new Map();

        this.menu.setHeader('audio-headphones-symbolic', 'Nothing Ear (3)', '');
        this._buildMenu();

        this.connect('clicked', () => this._onToggleClicked());
        this.menu.connect('open-state-changed', (_menu, isOpen) => {
            if (isOpen)
                this.refresh();
        });
    }

    _buildMenu() {
        // Battery readout row
        this._batteryItem = new PopupMenu.PopupImageMenuItem('Battery: —', 'battery-symbolic');
        this._batteryItem.reactive = false;
        this.menu.addMenuItem(this._batteryItem);

        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        // Primary Noise Control section (directly accessible)
        const ancSection = new PopupMenu.PopupMenuSection();
        for (const mode of ANC_MODES) {
            const item = new PopupMenu.PopupImageMenuItem(mode.label, mode.icon);
            item.setOrnament(PopupMenu.Ornament.NONE);
            item.connect('activate', () => this._sendCommand(['--anc', mode.id]));
            ancSection.addMenuItem(item);
            this._ancItems.set(mode.id, item);

            if (mode.id === 'adaptive')
                ancSection.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        }
        this.menu.addMenuItem(ancSection);

        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        // Equalizer submenu
        this._eqSubMenu = new PopupMenu.PopupSubMenuMenuItem('Equalizer', true);
        this._eqSubMenu.icon.icon_name = 'multimedia-equalizer-symbolic';
        for (const preset of EQ_PRESETS) {
            const item = new PopupMenu.PopupMenuItem(preset.label);
            item.setOrnament(PopupMenu.Ornament.NONE);
            item.connect('activate', () => this._sendCommand(['--eq', preset.id]));
            this._eqSubMenu.menu.addMenuItem(item);
            this._eqItems.set(preset.id, item);
        }
        this.menu.addMenuItem(this._eqSubMenu);

        // Bass & Spatial Audio submenu
        this._soundSubMenu = new PopupMenu.PopupSubMenuMenuItem('Sound & Bass', true);
        this._soundSubMenu.icon.icon_name = 'audio-speakers-symbolic';

        const spatialHeader = new PopupMenu.PopupMenuItem('Spatial Audio');
        spatialHeader.reactive = false;
        this._soundSubMenu.menu.addMenuItem(spatialHeader);
        for (const [id, label] of [['off', 'Off'], ['fixed', 'Fixed']]) {
            const item = new PopupMenu.PopupMenuItem(label);
            item.setOrnament(PopupMenu.Ornament.NONE);
            item.connect('activate', () => this._sendCommand(['--spatial', id]));
            this._soundSubMenu.menu.addMenuItem(item);
            this._spatialItems.set(id, item);
        }

        this._soundSubMenu.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        const bassHeader = new PopupMenu.PopupMenuItem('Ultra Bass');
        bassHeader.reactive = false;
        this._soundSubMenu.menu.addMenuItem(bassHeader);
        for (const opt of BASS_OPTIONS) {
            const item = new PopupMenu.PopupMenuItem(opt.label);
            item.setOrnament(PopupMenu.Ornament.NONE);
            item.connect('activate', () => this._sendCommand(['--bass', opt.id]));
            this._soundSubMenu.menu.addMenuItem(item);
            this._bassItems.set(opt.id, item);
        }

        this._soundSubMenu.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        this._personalSoundSwitch = new PopupMenu.PopupSwitchMenuItem('Personal Sound', false);
        this._personalSoundSwitch.connect('toggled', (_item, state) => {
            if (!this._updatingUI)
                this._sendCommand(['--personal-sound', state ? 'on' : 'off']);
        });
        this._soundSubMenu.menu.addMenuItem(this._personalSoundSwitch);

        this.menu.addMenuItem(this._soundSubMenu);

        // Ear (3) Features submenu (Super Mic, In-Ear, Low Latency, etc.)
        this._featuresSubMenu = new PopupMenu.PopupSubMenuMenuItem('Ear (3) Features', true);
        this._featuresSubMenu.icon.icon_name = 'preferences-system-symbolic';

        this._inEarSwitch = new PopupMenu.PopupSwitchMenuItem('In-Ear Detection', false);
        this._inEarSwitch.connect('toggled', (_item, state) => {
            if (!this._updatingUI)
                this._sendCommand(['--in-ear', state ? 'on' : 'off']);
        });
        this._featuresSubMenu.menu.addMenuItem(this._inEarSwitch);

        this._lowLatencySwitch = new PopupMenu.PopupSwitchMenuItem('Low Latency Mode', false);
        this._lowLatencySwitch.connect('toggled', (_item, state) => {
            if (!this._updatingUI)
                this._sendCommand(['--low-latency', state ? 'on' : 'off']);
        });
        this._featuresSubMenu.menu.addMenuItem(this._lowLatencySwitch);

        this._callTransparencySwitch = new PopupMenu.PopupSwitchMenuItem('Auto-Transparency (Calls)', false);
        this._callTransparencySwitch.connect('toggled', (_item, state) => {
            if (!this._updatingUI)
                this._sendCommand(['--call-transparency', state ? 'on' : 'off']);
        });
        this._featuresSubMenu.menu.addMenuItem(this._callTransparencySwitch);

        this._featuresSubMenu.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        this._superMicSwitch = new PopupMenu.PopupSwitchMenuItem('Super Mic', false);
        this._superMicSwitch.connect('toggled', (_item, state) => {
            if (!this._updatingUI)
                this._sendCommand(['--super-mic', state ? 'on' : 'off']);
        });
        this._featuresSubMenu.menu.addMenuItem(this._superMicSwitch);

        for (const mode of MIC_MODES) {
            const item = new PopupMenu.PopupMenuItem(`Mic: ${mode.label}`);
            item.setOrnament(PopupMenu.Ornament.NONE);
            item.connect('activate', () => this._sendCommand(['--mic-mode', mode.id]));
            this._featuresSubMenu.menu.addMenuItem(item);
            this._micModeItems.set(mode.id, item);
        }

        this._walkieTalkieSwitch = new PopupMenu.PopupSwitchMenuItem('Walkie-Talkie Mode', false);
        this._walkieTalkieSwitch.connect('toggled', (_item, state) => {
            if (!this._updatingUI)
                this._sendCommand(['--walkie-talkie', state ? 'on' : 'off']);
        });
        this._featuresSubMenu.menu.addMenuItem(this._walkieTalkieSwitch);

        this.menu.addMenuItem(this._featuresSubMenu);

        this.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        // Footer actions
        const refreshItem = new PopupMenu.PopupImageMenuItem('Refresh Status', 'view-refresh-symbolic');
        refreshItem.connect('activate', () => this.refresh());
        this.menu.addMenuItem(refreshItem);

        const settingsItem = new PopupMenu.PopupImageMenuItem('Settings', 'emblem-system-symbolic');
        settingsItem.connect('activate', () => {
            Main.panel.closeQuickSettings();
            this._extension.openPreferences();
        });
        this.menu.addMenuItem(settingsItem);
    }

    _onToggleClicked() {
        if (!this._state || !this._state.connected || this._state.error) {
            this.checked = false;
            this.refresh();
            return;
        }
        const target = this._state.anc === 'off' ? (this._lastActiveAnc || 'high') : 'off';
        this._sendCommand(['--anc', target]);
    }

    refresh() {
        this._sendCommand(['--status']);
    }

    _buildArgv(extraArgs) {
        const argv = ['python3', this._controllerPath, '--json'];
        const addr = this._settings.get_string('device-address').trim();
        if (addr)
            argv.push('--address', addr);
        const channel = this._settings.get_int('rfcomm-channel');
        argv.push('--channel', String(channel));
        argv.push(...extraArgs);
        return argv;
    }

    _sendCommand(extraArgs) {
        if (this._destroyed)
            return;

        if (this._busy) {
            // Keep the latest write command over a plain status refresh
            if (extraArgs[0] !== '--status' || !this._pendingArgs)
                this._pendingArgs = extraArgs;
            return;
        }

        this._busy = true;
        const argv = this._buildArgv(extraArgs);

        let proc;
        try {
            proc = Gio.Subprocess.new(
                argv,
                Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE
            );
        } catch (e) {
            console.error(`Nothing Ear (3) spawn error: ${e}`);
            this._busy = false;
            return;
        }

        proc.communicate_utf8_async(null, this._cancellable, (p, res) => {
            let stdout = '';
            try {
                const [, out] = p.communicate_utf8_finish(res);
                stdout = (out || '').trim();
            } catch (e) {
                if (!e.matches?.(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                    console.error(`Nothing Ear (3) subprocess error: ${e}`);
            }

            if (this._destroyed)
                return;

            if (stdout) {
                try {
                    const data = JSON.parse(stdout);
                    this._applyState(data);
                } catch (e) {
                    console.error(`Nothing Ear (3) JSON parse error: ${e} (${stdout})`);
                }
            }

            this._busy = false;
            if (this._pendingArgs) {
                const next = this._pendingArgs;
                this._pendingArgs = null;
                this._sendCommand(next);
            }
        });
    }

    _formatBatteryShort(battery) {
        if (!battery)
            return '';
        const l = battery.left;
        const r = battery.right;
        if (l && r) {
            if (l.level === r.level)
                return `${l.level}%`;
            return `L ${l.level}% R ${r.level}%`;
        }
        if (l)
            return `L ${l.level}%`;
        if (r)
            return `R ${r.level}%`;
        if (battery.single)
            return `${battery.single.level}%`;
        return '';
    }

    _formatBatteryDetailed(battery) {
        if (!battery)
            return 'Battery: Unknown';
        const parts = [];
        for (const [key, label] of [['left', 'L'], ['right', 'R'], ['case', 'Case'], ['single', 'Battery']]) {
            const entry = battery[key];
            if (entry)
                parts.push(`${label} ${entry.level}%${entry.charging ? ' ⚡' : ''}`);
        }
        return parts.length > 0 ? parts.join('  ·  ') : 'Battery: Unknown';
    }

    _applyState(data) {
        this._state = data;
        this._updatingUI = true;

        try {
            const connected = Boolean(data.connected);
            const title = data.name || 'Nothing Ear (3)';
            this.title = title;

            if (connected && data.anc && data.anc !== 'off')
                this._lastActiveAnc = data.anc;

            const ancMeta = ANC_MODES.find(m => m.id === data.anc);
            const batShort = this._formatBatteryShort(data.battery);

            if (!connected) {
                this.checked = false;
                this.subtitle = 'Disconnected';
                this.menu.setHeader('audio-headphones-symbolic', title, 'Disconnected');
                this._batteryItem.label.text = data.error || 'Disconnected';
            } else if (data.error) {
                this.checked = false;
                this.subtitle = batShort ? `Busy • ${batShort}` : 'Channel busy';
                this.menu.setHeader('audio-headphones-symbolic', title, data.error);
                this._batteryItem.label.text = this._formatBatteryDetailed(data.battery);
            } else {
                this.checked = Boolean(data.anc && data.anc !== 'off');
                const modeLabel = ancMeta ? ancMeta.shortLabel : 'Connected';
                this.subtitle = batShort ? `${modeLabel} • ${batShort}` : modeLabel;
                const fwText = data.firmware ? `v${data.firmware}` : 'Connected';
                this.menu.setHeader('audio-headphones-symbolic', title, fwText);
                this._batteryItem.label.text = this._formatBatteryDetailed(data.battery);
            }

            // Update ANC checkmarks
            for (const [id, item] of this._ancItems.entries()) {
                item.setOrnament(data.anc === id ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
                item.setSensitive(connected && !data.error);
            }

            // Update EQ checkmarks & submenu title
            const eqMeta = EQ_PRESETS.find(p => p.id === data.eq);
            this._eqSubMenu.label.text = eqMeta ? `Equalizer (${eqMeta.label})` : 'Equalizer';
            for (const [id, item] of this._eqItems.entries()) {
                item.setOrnament(data.eq === id ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
                item.setSensitive(connected && !data.error);
            }

            // Update Spatial Audio checkmarks
            for (const [id, item] of this._spatialItems.entries()) {
                item.setOrnament(data.spatial === id ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
                item.setSensitive(connected && !data.error);
            }

            // Update Bass Enhance checkmarks
            const activeBass = data.bass
                ? (data.bass.enabled ? String(data.bass.level || 1) : 'off')
                : null;
            for (const [id, item] of this._bassItems.entries()) {
                item.setOrnament(activeBass === id ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
                item.setSensitive(connected && !data.error);
            }

            // Update toggles
            this._personalSoundSwitch.setToggleState(Boolean(data.personalSound));
            this._personalSoundSwitch.setSensitive(connected && !data.error);

            this._inEarSwitch.setToggleState(Boolean(data.inEar));
            this._inEarSwitch.setSensitive(connected && !data.error);

            this._lowLatencySwitch.setToggleState(Boolean(data.lowLatency));
            this._lowLatencySwitch.setSensitive(connected && !data.error);

            this._callTransparencySwitch.setToggleState(Boolean(data.callTransparency));
            this._callTransparencySwitch.setSensitive(connected && !data.error);

            const superMicOn = Boolean(data.superMic);
            this._superMicSwitch.setToggleState(superMicOn);
            this._superMicSwitch.setSensitive(connected && !data.error);

            for (const [id, item] of this._micModeItems.entries()) {
                item.setOrnament(data.micMode === id ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE);
                item.setSensitive(connected && !data.error && superMicOn);
            }

            this._walkieTalkieSwitch.setToggleState(Boolean(data.walkieTalkie));
            this._walkieTalkieSwitch.setSensitive(connected && !data.error);

            // Visibility preference
            const hideDisconnected = this._settings.get_boolean('hide-when-disconnected');
            this.visible = connected || !hideDisconnected;

            if (this._onStateChanged)
                this._onStateChanged(data);
        } finally {
            this._updatingUI = false;
        }
    }

    updateVisibility() {
        const connected = Boolean(this._state?.connected);
        const hideDisconnected = this._settings.get_boolean('hide-when-disconnected');
        this.visible = connected || !hideDisconnected;
    }

    destroy() {
        this._destroyed = true;
        if (this._cancellable) {
            this._cancellable.cancel();
            this._cancellable = null;
        }
        super.destroy();
    }
});

const NothingEar3Indicator = GObject.registerClass({
    GTypeName: 'NothingEar3Indicator',
}, class NothingEar3Indicator extends QuickSettings.SystemIndicator {
    _init(extension, settings) {
        super._init();

        this._settings = settings;
        this._isConnected = false;

        this._indicator = this._addIndicator();
        this._indicator.icon_name = 'audio-headphones-symbolic';
        this._indicator.visible = false;

        this._toggle = new NothingEar3Toggle(extension, settings, state => {
            this._isConnected = Boolean(state?.connected);
            this._syncIndicator();
        });
        this.quickSettingsItems.push(this._toggle);

        Main.panel.statusArea.quickSettings.addExternalIndicator(this);
    }

    _syncIndicator() {
        const showIcon = this._settings.get_boolean('show-panel-indicator');
        this._indicator.visible = showIcon && this._isConnected;
    }

    refresh() {
        this._toggle.refresh();
    }

    onSettingsChanged() {
        this._syncIndicator();
        this._toggle.updateVisibility();
    }

    destroy() {
        this.quickSettingsItems.forEach(item => item.destroy());
        super.destroy();
    }
});

export default class NothingEar3Extension extends Extension {
    enable() {
        this._settings = this.getSettings();
        this._indicator = new NothingEar3Indicator(this, this._settings);
        this._pollTimerId = null;
        this._debounceTimerId = null;
        this._settingsSignalIds = [];
        this._dbusSubId = null;

        this._settingsSignalIds.push(
            this._settings.connect('changed::show-panel-indicator', () => this._indicator.onSettingsChanged()),
            this._settings.connect('changed::hide-when-disconnected', () => this._indicator.onSettingsChanged()),
            this._settings.connect('changed::device-address', () => this._indicator.refresh()),
            this._settings.connect('changed::rfcomm-channel', () => this._indicator.refresh()),
            this._settings.connect('changed::poll-interval', () => this._resetPollTimer())
        );

        this._subscribeBluez();
        this._resetPollTimer();
        this._indicator.refresh();
    }

    _subscribeBluez() {
        try {
            this._dbusSubId = Gio.DBus.system.signal_subscribe(
                'org.bluez',
                'org.freedesktop.DBus.Properties',
                'PropertiesChanged',
                null,
                'org.bluez.Device1',
                Gio.DBusSignalFlags.NONE,
                (_conn, _sender, _path, _iface, _signal, params) => {
                    try {
                        const [, changed] = params.deepUnpack();
                        if ('Connected' in changed)
                            this._scheduleDebouncedRefresh();
                    } catch (_e) {
                        // Ignore malformed D-Bus payloads
                    }
                }
            );
        } catch (e) {
            console.error(`Nothing Ear (3) BlueZ watch error: ${e}`);
        }
    }

    _scheduleDebouncedRefresh() {
        if (this._debounceTimerId) {
            GLib.Source.remove(this._debounceTimerId);
            this._debounceTimerId = null;
        }
        this._debounceTimerId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1200, () => {
            this._debounceTimerId = null;
            if (this._indicator)
                this._indicator.refresh();
            return GLib.SOURCE_REMOVE;
        });
    }

    _resetPollTimer() {
        if (this._pollTimerId) {
            GLib.Source.remove(this._pollTimerId);
            this._pollTimerId = null;
        }
        const seconds = this._settings.get_int('poll-interval');
        if (seconds > 0) {
            this._pollTimerId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, seconds, () => {
                if (this._indicator)
                    this._indicator.refresh();
                return GLib.SOURCE_CONTINUE;
            });
        }
    }

    disable() {
        if (this._dbusSubId !== null) {
            Gio.DBus.system.signal_unsubscribe(this._dbusSubId);
            this._dbusSubId = null;
        }
        if (this._debounceTimerId) {
            GLib.Source.remove(this._debounceTimerId);
            this._debounceTimerId = null;
        }
        if (this._pollTimerId) {
            GLib.Source.remove(this._pollTimerId);
            this._pollTimerId = null;
        }
        if (this._settings && this._settingsSignalIds) {
            for (const id of this._settingsSignalIds)
                this._settings.disconnect(id);
            this._settingsSignalIds = [];
        }
        if (this._indicator) {
            this._indicator.destroy();
            this._indicator = null;
        }
        this._settings = null;
    }
}
