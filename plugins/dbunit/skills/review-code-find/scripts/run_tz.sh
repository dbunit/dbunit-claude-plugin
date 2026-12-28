#!/bin/bash
# Runs the whole unit suite of a compiled snapshot in other time zones.
# It needs a pom that gives the time zone of the tests as the property test.timezone: Maven ignores a
# property that no pom reads, and the tests would pass in the zone of this computer. The one of
# dbunit-extension pins Europe/Berlin, which hides west-of-UTC date bugs. There, UTC always fails the
# canary NonUtcDefaultTimeZoneTest by design, and a zone takes about 5 minutes.
# usage: run_tz.sh <snapshot dir> <work dir> [zone ...]
copy="$1"; work="$2"; shift 2
if [ -z "$copy" ] || [ -z "$work" ]; then
  echo "usage: run_tz.sh <snapshot dir> <work dir> [zone ...]" >&2
  exit 2
fi
zones="$*"
[ -z "$zones" ] && zones="America/Chicago Asia/Kolkata Pacific/Kiritimati Australia/Lord_Howe UTC"
cd "$copy" || exit 1
if ! grep -qs 'test\.timezone' pom.xml; then
  echo "the pom.xml of $copy does not read test.timezone, so the tests would not run in another time zone" >&2
  exit 1
fi
for tz in $zones; do
  name=$(echo "$tz" | tr '/' '_')
  ./mvnw -o -B test -Dtest.timezone="$tz" -Dmaven.test.failure.ignore=true > "$work/tz-$name.log" 2>&1
  echo "exit=$?" >> "$work/tz-$name.log"
  mkdir -p "$work/tz-reports-$name"
  cp target/surefire-reports/*.txt "$work/tz-reports-$name/" 2>/dev/null
done
echo done > "$work/tz-done.txt"
