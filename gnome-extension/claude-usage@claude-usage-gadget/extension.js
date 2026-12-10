// Claude Usage — GNOME Shell top-bar button.
//
// The Python app (claude-usage-gadget) does all the work; this extension only
// shows its icon + label in the top bar. Left click shows/hides the desktop
// meter, right click opens the icon-button bar, middle click refreshes. Talks to the app over D-Bus:
// io.github.ClaudeUsageGadget
//
// Click handling follows the same pattern as Ubuntu's own AppIndicator
// extension: a registered PanelMenu.Button subclass overriding vfunc_event.

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const BUS_NAME = 'io.github.ClaudeUsageGadget';
const OBJ_PATH = '/io/github/ClaudeUsageGadget';
const IFACE = 'io.github.ClaudeUsageGadget';
const FALLBACK_ICON = 'utilities-system-monitor-symbolic';

const ClaudeUsageButton = GObject.registerClass(
class ClaudeUsageButton extends PanelMenu.Button {
    _init(onClick, onRightClick, onMiddleClick) {
        // dontCreateMenu = true: no dropdown menu, the click is ours
        super._init(0.0, 'Claude Usage', true);
        this._onClick = onClick;
        this._onRightClick = onRightClick;
        this._onMiddleClick = onMiddleClick;

        const box = new St.BoxLayout({style_class: 'panel-status-menu-box claude-usage-box'});
        this.icon = new St.Icon({
            icon_name: FALLBACK_ICON,
            style_class: 'system-status-icon claude-usage-icon',
        });
        this.label = new St.Label({
            text: 'Claude',
            y_align: Clutter.ActorAlign.CENTER,
            style_class: 'claude-usage-label',
        });
        box.add_child(this.icon);
        box.add_child(this.label);
        this.add_child(box);
    }

    vfunc_event(event) {
        const type = event.type();
        if (type === Clutter.EventType.BUTTON_PRESS) {
            const b = event.get_button();
            if (b === Clutter.BUTTON_SECONDARY)
                this._onRightClick?.();      // icon-button bar
            else if (b === Clutter.BUTTON_MIDDLE)
                this._onMiddleClick?.();     // refresh
            else
                this._onClick?.();           // show / hide the meter
            return Clutter.EVENT_STOP;
        }
        if (type === Clutter.EventType.TOUCH_BEGIN) {
            this._onClick?.();
            return Clutter.EVENT_STOP;
        }
        return Clutter.EVENT_PROPAGATE;
    }
});

export default class ClaudeUsageExtension extends Extension {
    enable() {
        this._running = false;
        this._button = new ClaudeUsageButton(
            () => this._call('TogglePopup'),   // left: show/hide the desktop meter
            () => this._call('TogglePanel'),   // right: icon-button bar
            () => this._command('refresh'));
        Main.panel.addToStatusArea(this.uuid, this._button, 0, 'right');

        this._signalId = Gio.DBus.session.signal_subscribe(
            BUS_NAME, IFACE, 'StateChanged', OBJ_PATH, null,
            Gio.DBusSignalFlags.NONE,
            (_c, _s, _p, _i, _sig, params) => {
                const [label, icon] = params.deepUnpack();
                this._setState(label, icon);
            });

        this._watchId = Gio.bus_watch_name(
            Gio.BusType.SESSION, BUS_NAME, Gio.BusNameWatcherFlags.NONE,
            () => {
                this._running = true;
                this._fetchState();
            },
            () => {
                this._running = false;
                this._setState('Claude', '');
                this._button?.set_opacity(160);
            });
    }

    disable() {
        if (this._signalId) {
            Gio.DBus.session.signal_unsubscribe(this._signalId);
            this._signalId = 0;
        }
        if (this._watchId) {
            Gio.bus_unwatch_name(this._watchId);
            this._watchId = 0;
        }
        this._button?.destroy();
        this._button = null;
    }

    _setState(label, icon) {
        if (!this._button)
            return;
        this._button.label.text = label || '';
        this._button.label.visible = !!label;
        if (icon && GLib.file_test(icon, GLib.FileTest.EXISTS))
            this._button.icon.gicon = Gio.icon_new_for_string(icon);
        else
            this._button.icon.icon_name = FALLBACK_ICON;
        if (this._running)
            this._button.set_opacity(255);
    }

    _fetchState() {
        Gio.DBus.session.call(
            BUS_NAME, OBJ_PATH, IFACE, 'GetState', null,
            new GLib.VariantType('(ss)'), Gio.DBusCallFlags.NONE, 3000, null,
            (conn, res) => {
                try {
                    const [label, icon] = conn.call_finish(res).deepUnpack();
                    this._setState(label, icon);
                } catch (e) {
                    console.warn(`Claude Usage: GetState failed: ${e.message}`);
                }
            });
    }

    _command(name) {
        if (!this._running)
            return;
        Gio.DBus.session.call(
            BUS_NAME, OBJ_PATH, IFACE, 'Command', new GLib.Variant('(s)', [name]),
            null, Gio.DBusCallFlags.NONE, 3000, null, null);
    }

    _call(method) {
        if (!this._running) {
            // app not running: start it
            try {
                const exe = GLib.build_filenamev(
                    [GLib.get_home_dir(), '.local', 'bin', 'claude-usage-gadget']);
                Gio.Subprocess.new([exe], Gio.SubprocessFlags.NONE);
            } catch (e) {
                Main.notify('Claude Usage', `Could not start the app: ${e.message}`);
            }
            return;
        }
        const [x, y] = this._button.get_transformed_position();
        const [w, h] = this._button.get_transformed_size();
        Gio.DBus.session.call(
            BUS_NAME, OBJ_PATH, IFACE, method,
            new GLib.Variant('(iii)', [Math.round(x + w), Math.round(y + h),
                Math.round(global.stage.width)]),
            null, Gio.DBusCallFlags.NONE, 3000, null, null);
    }
}
