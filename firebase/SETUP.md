# Set up team sharing (about 10 minutes, free)

Until this is done, plans are saved only on the device they were made on.

1. Go to https://console.firebase.google.com and choose **Create a project**. Name it `opmo-pit-wall`. Google Analytics is not needed. Stay on the free Spark plan. Do not use the existing scoring project.
2. **Build > Authentication > Get started > Email/Password**. Turn on the first switch and save.
3. **Authentication > Users > Add user**. Email: `pitwall@opmo.invalid`. The odd ending is deliberate: nobody can ever own that address, so nobody can reset its password by email. Password: a new, long one just for this. This is the team password you share with drivers.
4. **Authentication > Settings > User actions**. Turn off **Enable create (sign-up)** and **Enable delete**. This keeps strangers out.
5. **Build > Firestore Database > Create database**. Pick a location near most of the team and start in **production mode**.
6. **Firestore Database > Rules**. Replace everything there with the contents of `firebase/firestore.rules` and choose **Publish**.
7. **Project settings (gear) > Your apps > Web (`</>`)**. Register an app called `Pit Wall`, without Hosting. Copy the `firebaseConfig` block and paste it to Claude. It is not a secret. Never send the password.

## Live car data (added for the Pit Wall app)

1. In the same `opmo-pit-wall` project: **Databases & Storage > Realtime Database > Create database**. Keep the suggested location (United States) and start in **locked mode**.
2. Open its **Rules** tab. Replace everything there with the contents of `firebase/database.rules.json` and choose **Publish**.
3. Copy the address shown on the **Data** tab. It should be `https://opmo-pit-wall-default-rtdb.firebaseio.com`. If it is different, it has to be changed in `helper/cloud.py` and `docs/js/firebase-config.js`.

The free plan allows 100 connections at once and about 360 MB of downloads a day. One person watching the Live page for 24 hours uses about 20 MB, and the driver's app about the same.

## Locking someone out

To lock someone out, open **Authentication > Users**, delete the team account, add it again with a new password and share that. Pages already open can keep working for up to an hour.
