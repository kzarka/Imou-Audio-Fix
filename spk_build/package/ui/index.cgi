#!/bin/sh
# Dynamically extract hostname/IP from HTTP_HOST to redirect to port 8088
HOST=$(echo "$HTTP_HOST" | cut -d':' -f1)
if [ -z "$HOST" ]; then
    HOST="$SERVER_NAME"
fi
if [ -z "$HOST" ]; then
    HOST="localhost"
fi

echo "Status: 302 Found"
echo "Location: http://${HOST}:8088/"
echo ""
