# This file is part of openmediavault-standbysystemdisk.
#
# openmediavault-standbysystemdisk is free software: you can redistribute it
# and/or modify it under the terms of the GNU General Public License as
# published by the Free Software Foundation, either version 3 of the
# License, or any later version.
#
# openmediavault-standbysystemdisk is distributed in the hope that it will be
# useful, but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with openmediavault-standbysystemdisk. If not, see
# <http://www.gnu.org/licenses/>.

# Writes the settings for the plugin's helper and for the clone tool
# (os-clone, docs/engine-contract.md), the clone timer's schedule and the
# apt hook. The clone tool ships in this package as /usr/sbin/os-clone.

{% set config = salt['omv_conf.get']('conf.service.standbysystemdisk') %}
# Mails: OMV email on and the "standbysystemdisk" event ticked.
{% set email_config = salt['omv_conf.get']('conf.system.notification.email') %}
{% set notification = salt['omv_conf.get_by_filter'](
  'conf.system.notification.notification',
  {'operator': 'stringEquals', 'arg0': 'id', 'arg1': 'standbysystemdisk'}) %}
{# Off until the event is ticked: the Events page shows a never-saved
   event as unticked, and the watcher must agree with it. #}
{% set notify = (email_config.enable | to_bool) and
  (notification | length > 0 and notification[0].enable | to_bool) %}
{% set active = config.enable | to_bool and config.standbyserial != '' %}
{# systemd has no '*' weekday: daily has none, weekly is 'Sun '. #}
{% set weekday = {'daily': '', 'weekly': 'Sun '} %}
{% set oncalendar = '' %}
{% if config.schedule in weekday %}
{% set oncalendar = '%s*-*-* %02d:00:00' | format(weekday[config.schedule], config.hour | int) %}
{% endif %}
{% set excludes = config.excludes.split('\n') | map('trim') | reject('equalto', '') | list %}

{% set copywhen = 'always' if config.get('copywhen') == 'always' else 'settled' %}
{% set bootentry = config.get('bootentry', True) | to_bool %}

configure_standbysystemdisk_helper:
  file.managed:
    - name: "/etc/openmediavault-standbysystemdisk/config.json"
    - source:
      - salt://{{ tpldir }}/files/config_json.j2
    - template: jinja
    - context:
        config: {{ {
          'enable': config.enable | to_bool,
          'serial': config.standbyserial,
          'bootserial': config.standbybootserial,
          'holddays': config.holddays | int,
          'schedule': config.schedule,
          'copywhen': copywhen,
          'settledays': config.get('settledays', 2) | int,
          'hour': config.hour | int,
          'aptclone': config.aptclone | to_bool,
          'staledays': config.staledays | int,
          'bootentry': bootentry,
          'notify': notify} | json }}
    - makedirs: True
    - user: root
    - group: root
    - mode: '0644'

{% if config.standbyserial != '' %}

configure_os_clone:
  file.managed:
    - name: "/etc/os-clone/os-clone.conf"
    - contents: |
        {{ pillar['headers']['auto_generated'] }}
        {{ pillar['headers']['warning'] }}
        # Settings for os-clone, from System > Standby system disk.
        STANDBY_ROOT_SERIAL="{{ config.standbyserial }}"
        STANDBY_BOOT_SERIAL="{{ config.standbybootserial }}"
        EXCLUDES_FILE="/etc/os-clone/excludes"
        NVRAM_LABEL="OMV standby"
        # Add the firmware boot entry NVRAM_LABEL once, after the main system.
        NVRAM="{{ 'yes' if bootentry else 'no' }}"
        # Copy changes once the system has stayed the same for SETTLE_DAYS
        # ("settled"), or at every scheduled run and before every update
        # ("always", with the hold after an update).
        SCHEDULED_COPY="{{ copywhen }}"
        SETTLE_DAYS="{{ config.get('settledays', 2) | int }}"
        HOLD_AFTER_UPDATE_DAYS="{{ config.holddays | int if config.aptclone | to_bool else 0 }}"
        # The plugin's watcher sends the mails.
        MAIL_ON_FAILURE="no"
        SCHEDULE="{{ oncalendar if active else '' }}"
        APT_HOOK="{{ 'yes' if active and config.aptclone | to_bool else 'no' }}"
    - makedirs: True
    - user: root
    - group: root
    - mode: '0644'

configure_os_clone_excludes:
  file.managed:
    - name: "/etc/os-clone/excludes"
    - contents: |
        {{ pillar['headers']['auto_generated'] }}
        {{ pillar['headers']['warning'] }}
        # Folders os-clone leaves out, one per line.
        {%- for path in excludes %}
        {{ path }}
        {%- endfor %}
    - makedirs: True
    - user: root
    - group: root
    - mode: '0644'

{% endif %}

# The schedule. The timer unit ships with the package; this drop-in sets
# when it fires.
configure_standbysystemdisk_clone_timer:
  file.managed:
    - name: "/etc/systemd/system/standbysystemdisk-clone.timer.d/openmediavault.conf"
    - contents: |
        {{ pillar['headers']['auto_generated'] }}
        {{ pillar['headers']['warning'] }}
        [Timer]
        OnCalendar=
        OnCalendar={{ oncalendar or '*-*-* 03:00:00' }}
    - makedirs: True
    - user: root
    - group: root
    - mode: '0644'

standbysystemdisk_systemctl_daemon_reload:
  module.run:
    - service.systemctl_reload:
    - onchanges:
      - file: configure_standbysystemdisk_clone_timer

{% if active and oncalendar %}

start_standbysystemdisk_clone_timer:
  service.running:
    - name: standbysystemdisk-clone.timer
    - enable: True
    - watch:
      - file: configure_standbysystemdisk_clone_timer
    - require:
      - module: standbysystemdisk_systemctl_daemon_reload

{% else %}

stop_standbysystemdisk_clone_timer:
  service.dead:
    - name: standbysystemdisk-clone.timer
    - enable: False

{% endif %}

{% if active %}

start_standbysystemdisk_watch_timer:
  service.running:
    - name: standbysystemdisk-watch.timer
    - enable: True

{% else %}

stop_standbysystemdisk_watch_timer:
  service.dead:
    - name: standbysystemdisk-watch.timer
    - enable: False

{% endif %}

# Clone before packages change. The test keeps apt working if the plugin
# is removed without this file (postrm deletes it too).
{% if active and config.aptclone | to_bool %}

configure_standbysystemdisk_apt_hook:
  file.managed:
    - name: "/etc/apt/apt.conf.d/05openmediavault-standbysystemdisk"
    - contents: |
        // {{ pillar['headers']['auto_generated'] }}
        // {{ pillar['headers']['warning'] }}
        // Copy the system to the standby disk before dpkg changes anything.
        // A failed copy stops apt; STANDBYSYSTEMDISK_SKIP=1 overrides that.
        DPkg::Pre-Invoke { "if [ -x /usr/sbin/omv-standbysystemdisk ]; then /usr/sbin/omv-standbysystemdisk apt-hook; fi"; };
    - user: root
    - group: root
    - mode: '0644'

{% else %}

remove_standbysystemdisk_apt_hook:
  file.absent:
    - name: "/etc/apt/apt.conf.d/05openmediavault-standbysystemdisk"

{% endif %}
