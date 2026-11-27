#!/bin/sh
# Creates .signing/signing.p12: a self-signed code-signing certificate used only to sign local macOS builds.
# It is not trusted by Gatekeeper (first launch still needs "Open Anyway"); it only keeps the signature stable.
set -e
cd "$(dirname "$0")/.."
mkdir -p .signing && cd .signing
[ -f signing.p12 ] && { echo "Already exists: .signing/signing.p12"; exit 0; }
printf '[req]\ndistinguished_name=dn\nprompt=no\nx509_extensions=ext\n[dn]\nCN=ShopWise Local Signing\n[ext]\nbasicConstraints=critical,CA:false\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=critical,codeSigning\n' > cert.cnf
PW=$(openssl rand -hex 16); echo "$PW" > password.txt; chmod 600 password.txt
openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -keyout key.pem -out cert.pem -config cert.cnf 2>/dev/null
openssl pkcs12 -export -legacy -inkey key.pem -in cert.pem -name "ShopWise Local Signing" -out signing.p12 -passout "pass:$PW"
rm key.pem
echo "Created .signing/signing.p12"
