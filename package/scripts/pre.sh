#!/system/bin/sh
case $(getprop ro.build.product2) in
    CVEV.USA.S5W_M.V015.012.260507|ECOKMC.USA.S5W_M.V015.012.260507) ;;
    *) print -r -- 'HomeRoute requires the May 2026 US EV6 firmware (260507).'; exit 1 ;;
esac
[ "$(getprop ro.build.version.sdk)" = 19 ] || { print -r -- 'HomeRoute: Android API mismatch'; exit 1; }
print -r -- 'HomeRoute: firmware check passed'
exit 0
