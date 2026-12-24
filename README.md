# Comma four screens on sunnypilot

This branch is regular sunnypilot with a different look for the **comma four**. The original sunnypilot README is below.

> **This is a test version, and you use it at your own risk.** It was made for two personal cars and shared because people asked.
> It has been tested on a computer, but this branch has not been driven yet. Keep your eyes on the road and your hands ready, like
> with any driver assistance.

### What is different
- **Driving screen:** the camera fills the screen, with your speed, the speed limit and the set speed in a strip along the bottom, and the road name if you turn it on
- **Gap meter:** how many seconds you are behind the car ahead, when that is less than 1.8
- **Home screen:** a greeting, your car's name and the real sky for the time of day
- **After a drive:** a recap, and the line of the drive drawn as light
- **Loading screen:** a sunrise that changes with the seasons
- **Sounds:** softer engage, disengage and refuse chimes and one time prompts

Most parts have their own switch under settings, my car, and most of those start switched on, soft sounds included. The home screen and the
sunrise have no switch.

### What is not different
Steering, gas and brakes, car support, the safety code and driver monitoring are sunnypilot's own, without changes. Every "pay attention"
sound and every warning that repeats until you act is the stock one.

### What it remembers
Your daily drive totals and the list of states you have driven in are kept on the comma. This branch does not send them to sunnylink and
keeps them out of the backups and the drive logs. Switch off records, smoothness and state lines to stop adding to them. What sunnypilot itself logs
and uploads is unchanged, see User Data below.

### Good to know
- Only for the comma four. On a comma 3 or 3X the screens stay stock and only the chimes change, so there is no reason to install it there.
- Only the 2023 Honda CR-V and the Toyota Corolla have their own color, chime and picture. Other cars get the plain look.

### Install, and how to go back
1. Write down the address of the software you use now, so you can go back to it.
2. On the comma, uninstall the current software. During the setup, choose custom software.
3. Type `account/c4-screens`, with the name of the GitHub account this page belongs to in place of `account`.
4. Leave it plugged in. The first start takes much longer than usual, because the comma builds the software itself.

To go back, uninstall again and type the address you wrote down.

### License
This project uses software from Haibin Wen and SUNNYPILOT LLC and is licensed under a custom license requiring permission for use.
See [LICENSE.md](LICENSE.md) and [LICENSE](LICENSE).

---

![](https://user-images.githubusercontent.com/47793918/233812617-beab2e71-57b9-479e-8bff-c3931347ca40.png)

## 🌞 What is sunnypilot?
[sunnypilot](https://github.com/sunnyhaibin/sunnypilot) is a fork of comma.ai's openpilot, an open source driver assistance system. sunnypilot offers the user a unique driving experience for over 300+ supported car makes and models with modified behaviors of driving assist engagements. sunnypilot complies with comma.ai's safety rules as accurately as possible.

## 💭 Join our Community Forum
Join the official sunnypilot community forum to stay up to date with all the latest features and be a part of shaping the future of sunnypilot!
* https://community.sunnypilot.ai/

## Documentation
https://docs.sunnypilot.ai/ is your one stop shop for everything from features to installation to FAQ about the sunnypilot

## 🚘 Running on a dedicated device in a car
First, check out this list of items you'll need to [get started](https://community.sunnypilot.ai/t/getting-started-using-sunnypilot-in-your-supported-car/251).

## Installation
Next, refer to the sunnypilot community forum for [installation instructions](https://community.sunnypilot.ai/t/read-before-installing-sunnypilot/254), as well as a complete list of [Recommended Branch Installations](https://community.sunnypilot.ai/t/recommended-branch-installations/235).

## 🎆 Pull Requests
We welcome both pull requests and issues on GitHub. Bug fixes are encouraged.

Pull requests should be against the most current `master` branch.

## 📊 User Data

By default, sunnypilot uploads the driving data to comma servers. You can also access your data through [comma connect](https://connect.comma.ai/).

sunnypilot is open source software. The user is free to disable data collection if they wish to do so.

sunnypilot logs the road-facing camera, CAN, GPS, IMU, magnetometer, thermal sensors, crashes, and operating system logs.
The driver-facing camera and microphone are only logged if you explicitly opt-in in settings.

By using this software, you understand that use of this software or its related services will generate certain types of user data, which may be logged and stored at the sole discretion of comma. By accepting this agreement, you grant an irrevocable, perpetual, worldwide right to comma for the use of this data.

## Licensing

sunnypilot is released under the [MIT License](LICENSE). This repository includes original work as well as significant portions of code derived from [openpilot by comma.ai](https://github.com/commaai/openpilot), which is also released under the MIT license with additional disclaimers.

The original openpilot license notice, including comma.ai’s indemnification and alpha software disclaimer, is reproduced below as required:

> openpilot is released under the MIT license. Some parts of the software are released under other licenses as specified.
>
> Any user of this software shall indemnify and hold harmless Comma.ai, Inc. and its directors, officers, employees, agents, stockholders, affiliates, subcontractors and customers from and against all allegations, claims, actions, suits, demands, damages, liabilities, obligations, losses, settlements, judgments, costs and expenses (including without limitation attorneys’ fees and costs) which arise out of, relate to or result from any use of this software by user.
>
> **THIS IS ALPHA QUALITY SOFTWARE FOR RESEARCH PURPOSES ONLY. THIS IS NOT A PRODUCT.
> YOU ARE RESPONSIBLE FOR COMPLYING WITH LOCAL LAWS AND REGULATIONS.
> NO WARRANTY EXPRESSED OR IMPLIED.**

For full license terms, please see the [`LICENSE`](LICENSE) file.

## 💰 Support sunnypilot
If you find any of the features useful, consider becoming a [sponsor on GitHub](https://github.com/sponsors/sunnyhaibin) to support future feature development and improvements.


By becoming a sponsor, you will gain access to exclusive content, early access to new features, and the opportunity to directly influence the project's development.


<h3>GitHub Sponsor</h3>

<a href="https://github.com/sponsors/sunnyhaibin">
  <img src="https://user-images.githubusercontent.com/47793918/244135584-9800acbd-69fd-4b2b-bec9-e5fa2d85c817.png" alt="Become a Sponsor" width="300" style="max-width: 100%; height: auto;">
</a>
<br>

<h3>PayPal</h3>

<a href="https://paypal.me/sunnyhaibin0850" target="_blank">
<img src="https://www.paypalobjects.com/en_US/i/btn/btn_donateCC_LG.gif" alt="PayPal this" title="PayPal - The safer, easier way to pay online!" border="0" />
</a>
<br></br>

Your continuous love and support are greatly appreciated! Enjoy 🥰

<span>-</span> Jason, Founder of sunnypilot
