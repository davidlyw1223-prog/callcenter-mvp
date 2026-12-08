FROM safarov/freeswitch:1.10.12

# The upstream image is uid 0 but has no /etc/passwd, so do not set USER root.
COPY apply-patches.sh /usr/local/bin/apply-patches.sh
COPY docker-entrypoint.sh /usr/local/bin/docker-entrypoint.sh

# The upstream image is busybox-based and has no /tmp until we create it.
RUN chmod +x /usr/local/bin/apply-patches.sh /usr/local/bin/docker-entrypoint.sh \
    && mkdir -p /tmp /etc/freeswitch /var/log/freeswitch /var/lib/freeswitch/db /var/run/freeswitch /var/lib/cc/ivr \
    && cp -R /usr/share/freeswitch/conf/vanilla/. /etc/freeswitch/ \
    && /usr/local/bin/apply-patches.sh

ENTRYPOINT ["/usr/local/bin/docker-entrypoint.sh"]
