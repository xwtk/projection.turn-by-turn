#!/system/bin/sh
# The switches the EPP app shows (enhanced.projection ADDONS.md). The patched apps read tbt= and tbt_units= from
# /data/nemesis/epp/settings once, when they start (epp/Gate, native/gate/Gate.java); no line means on, and the car's units.
D=/data/nemesis/epp
umask 022
mkdir -p $D/switches || exit 1
chmod 755 /data/nemesis $D $D/switches
# addsw <key> <text>
addsw() {
    print -r -- "$2" > $D/switches/$1.new || return 1
    [ -s $D/switches/$1.new ] || { rm -f $D/switches/$1.new; return 1; }
    chmod 644 $D/switches/$1.new
    mv $D/switches/$1.new $D/switches/$1
}
addsw tbt "name=Turn-by-Turn Navigation Projection
summary=Directions from CarPlay and Android Auto navigation on the cluster and the HUD.
default=1
package=projection.turn-by-turn
applies=restart" || exit 1
addsw tbt_units "name=Turn-by-Turn Navigation Units
summary=Distances on the cluster and the HUD. Choose Kilometres or Miles when they don't follow the car's unit setting, or the car has none.
default=0
choices=Follow the Car|Kilometres|Miles
package=projection.turn-by-turn
applies=restart" || exit 1
exit 0
