#!/bin/sh
# Runtime settings that depend on environment variables.
# The image is busybox: keep this script POSIX and dependency-free.
set -eu
CONF=/etc/freeswitch
PASS="${FS_ESL_PASSWORD:-demoEsLpass}"
RTP="${EXTERNAL_RTP_IP:-127.0.0.1}"
SIP="${EXTERNAL_SIP_IP:-127.0.0.1}"
BIND="${SIP_BIND_IP:-127.0.0.1}"
DEF="${DEFAULT_SIP_PASSWORD:-agent1000}"

check_token() {
  label="$1"
  value="$2"
  case "$value" in
    *[!A-Za-z0-9.:_-]*)
      echo "$label must match [A-Za-z0-9.:_-]+ (got a shell-sensitive character)" >&2
      exit 1
      ;;
  esac
}

check_token FS_ESL_PASSWORD "$PASS"
check_token EXTERNAL_RTP_IP "$RTP"
check_token EXTERNAL_SIP_IP "$SIP"
check_token SIP_BIND_IP "$BIND"
check_token DEFAULT_SIP_PASSWORD "$DEF"

sed -i "s#data=\"external_rtp_ip=[^\"]*\"#data=\"external_rtp_ip=${RTP}\"#" "$CONF/vars.xml"
sed -i "s#data=\"external_sip_ip=[^\"]*\"#data=\"external_sip_ip=${SIP}\"#" "$CONF/vars.xml"
sed -i "s#default_password=[^\"]*#default_password=${DEF}#" "$CONF/vars.xml"

sed -i "s#<param name=\"password\" value=\"[^\"]*\"/>#<param name=\"password\" value=\"${PASS}\"/>#" \
  "$CONF/autoload_configs/event_socket.conf.xml"
sed -i "s#<param name=\"listen-ip\" value=\"[^\"]*\"/>#<param name=\"listen-ip\" value=\"127.0.0.1\"/>#" \
  "$CONF/autoload_configs/event_socket.conf.xml"

INT="$CONF/sip_profiles/internal.xml"
sed -i "s#<param name=\"rtp-ip\" value=\"[^\"]*\"/>#<param name=\"rtp-ip\" value=\"${BIND}\"/>#" "$INT"
sed -i "s#<param name=\"sip-ip\" value=\"[^\"]*\"/>#<param name=\"sip-ip\" value=\"${BIND}\"/>#" "$INT"
sed -i "s#<param name=\"ws-binding\"[[:space:]]*value=\"[^\"]*\"/>#<param name=\"ws-binding\" value=\"${BIND}:5066\"/>#" "$INT"
sed -i "s#<param name=\"wss-binding\" value=\"[^\"]*\"/>#<param name=\"wss-binding\" value=\"${BIND}:7443\"/>#" "$INT"

mkdir -p /tmp /var/log/freeswitch /var/lib/freeswitch/db /var/run/freeswitch /var/lib/cc/ivr \
  "$CONF/directory/default" "$CONF/dialplan/default" "$CONF/tls"

if [ ! -s "$CONF/tls/wss.pem" ]; then
  echo "missing $CONF/tls/wss.pem" >&2
  echo "Start the stack with docker compose so the cert-init service can write a localhost certificate." >&2
  exit 1
fi

if [ ! -f "$CONF/dialplan/default/50_cc_ivr.xml" ]; then
  printf '%s\n' '<include/>' > "$CONF/dialplan/default/50_cc_ivr.xml"
fi

echo "FreeSWITCH demo bind=${BIND} advertised-rtp=${RTP} domain=localhost"
exec /usr/bin/freeswitch -nf -nonat
