"""One-off interactive Garmin login to mint a token store locally.

Use this when the account has MFA enabled: the in-cluster app can't answer an
MFA prompt, so generate tokens here (prompts for the code) and copy the
directory into the pod's PVC:

    python login_local.py            # writes ./garmin-tokens/
    kubectl -n steps-dashboard cp garmin-tokens \
        $(kubectl -n steps-dashboard get pod -l app=steps-dashboard -o name | cut -d/ -f2):/data/garmin-tokens

Tokens last about a year; the app refreshes them in place after that seed.
"""
import getpass

import garminconnect

email = input("Garmin email: ")
password = getpass.getpass("Garmin password: ")
garmin = garminconnect.Garmin(email=email, password=password, return_on_mfa=True)
result1, result2 = garmin.login()
if result1 == "needs_mfa":
    code = input("MFA code: ")
    garmin.resume_login(result2, code)
garmin.garth.dump("garmin-tokens")
print("tokens written to ./garmin-tokens/")
