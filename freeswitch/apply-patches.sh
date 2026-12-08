#!/bin/sh
# Busybox-compatible patches on top of the vanilla FreeSWITCH config.
# Idempotent: safe to run more than once during image build.
set -eu
CONF="${CONF:-/etc/freeswitch}"
cd "$CONF"

sed -i 's#global_codec_prefs=OPUS,G722,PCMU,PCMA,H264,VP8#global_codec_prefs=OPUS,PCMU,PCMA#' vars.xml
sed -i 's#outbound_codec_prefs=OPUS,G722,PCMU,PCMA,H264,VP8#outbound_codec_prefs=OPUS,PCMU,PCMA#' vars.xml
sed -i 's#data="domain=[^"]*"#data="domain=localhost"#' vars.xml
sed -i 's#cmd="stun-set" data="external_rtp_ip=[^"]*"#cmd="set" data="external_rtp_ip=127.0.0.1"#' vars.xml
sed -i 's#cmd="stun-set" data="external_sip_ip=[^"]*"#cmd="set" data="external_sip_ip=127.0.0.1"#' vars.xml
sed -i 's#hold_music=local_stream://moh#hold_music=tone_stream://%(200,0,440,480)#' vars.xml
sed -i 's#internal_ssl_enable=false#internal_ssl_enable=true#' vars.xml

if ! grep -q 'data="certs_dir=' vars.xml; then
  sed -i 's#</include>#  <X-PRE-PROCESS cmd="set" data="certs_dir=/etc/freeswitch/tls"/>\n</include>#' vars.xml
fi

# mod_signalwire phones home. mod_verto binds extra ports we do not demo.
sed -i 's#^[[:space:]]*<load module="mod_signalwire"/>#    <!-- <load module="mod_signalwire"/> -->#' autoload_configs/modules.conf.xml
sed -i 's#^[[:space:]]*<load module="mod_verto"/>#    <!-- <load module="mod_verto"/> -->#' autoload_configs/modules.conf.xml

# No carrier gateways in the MVP. Re-enable external.xml in Phase 2.
for f in external.xml external-ipv6.xml internal-ipv6.xml; do
  if [ -f "sip_profiles/$f" ]; then
    mv "sip_profiles/$f" "sip_profiles/$f.noload"
  fi
done

if ! grep -q 'cc-mvp-dial' directory/default.xml; then
  awk '
    /name="dial-string"/ {
      print "      <param name=\"dial-string\" value=\"{rtp_secure_media=optional,media_webrtc=true,presence_id=${dialed_user}@${dialed_domain}}${sofia_contact(${dialed_user}@${dialed_domain})}\"/> <!-- cc-mvp-dial -->"
      next
    }
    { print }
  ' directory/default.xml > directory/default.xml.tmp
  mv directory/default.xml.tmp directory/default.xml
fi

if ! grep -q 'cc-mvp-acl' autoload_configs/acl.conf.xml; then
  sed -i 's#</network-lists>#    <list name="webrtc" default="allow">\n      <node type="allow" cidr="127.0.0.0/8"/>\n    </list>\n    <!-- cc-mvp-acl -->\n  </network-lists>#' autoload_configs/acl.conf.xml
fi

if ! grep -q 'cc-mvp-webrtc' sip_profiles/internal.xml; then
  awk '
    /wss-binding/ {
      print
      print "    <!-- cc-mvp-webrtc -->"
      print "    <param name=\"apply-candidate-acl\" value=\"webrtc\"/>"
      print "    <param name=\"aggressive-nat-detection\" value=\"true\"/>"
      print "    <param name=\"NDLB-received-in-nat-reg-contact\" value=\"true\"/>"
      print "    <param name=\"NDLB-force-rport\" value=\"true\"/>"
      print "    <param name=\"NDLB-broken-auth-hash\" value=\"true\"/>"
      print "    <param name=\"inbound-late-negotiation\" value=\"true\"/>"
      print "    <param name=\"tls-cert-dir\" value=\"/etc/freeswitch/tls\"/>"
      next
    }
    { print }
  ' sip_profiles/internal.xml > sip_profiles/internal.xml.tmp
  mv sip_profiles/internal.xml.tmp sip_profiles/internal.xml
fi

# Vanilla sends unanswered calls to voicemail prompts that are not installed.
# Drop that fallback so a missed call just ends.
awk '
  /loopback\/app=voicemail:default/ { hold1 = ""; hold2 = ""; next }
  {
    if (hold2 != "") print hold2
    hold2 = hold1
    hold1 = $0
  }
  END {
    if (hold2 != "") print hold2
    if (hold1 != "") print hold1
  }
' dialplan/default.xml > dialplan/default.xml.tmp
mv dialplan/default.xml.tmp dialplan/default.xml

mkdir -p dialplan/default directory/default tls
if [ ! -f dialplan/default/50_cc_ivr.xml ]; then
  printf '%s\n' '<include/>' > dialplan/default/50_cc_ivr.xml
fi
