# ABB EIO to CSV Converter

A lightweight utility for converting ABB RobotWare `EIO.cfg` configuration files into CSV files.

## Overview

The ABB EIO to CSV Converter was developed to simplify the integration of ABB industrial robots into PLC-based automation systems.

Manually transferring I/O configurations from ABB robot controllers to PLC engineering environments can be time-consuming and error-prone, especially when working with large signal configurations.

This tool simplifies the process by extracting and converting signal information into a structured CSV format for further processing.

## Features

- Import of ABB `EIO.cfg` configuration files
- Extraction of I/O signal information
- Export to CSV format
- Simplified preparation of PLC signal mappings
- External configuration file
- Standalone Windows executable
- No separate Python installation required when using the executable

## Download

The latest compiled version is available in the **Releases** section of this repository.

## Installation

1. Download the ZIP archive from the Releases section.
2. Extract all files into a directory of your choice.
3. Keep the configuration file in the same directory as the executable.
4. Launch the application.

No installation is required.

## Usage

1. Export or obtain the `EIO.cfg` file from your ABB robot controller or system backup.
2. Open the application.
3. Select the configuration file.
4. Convert the configuration into CSV format.
5. Use the generated CSV file for further processing or PLC engineering.

Always verify the generated signal mappings before using them in a production environment.

## Configuration

The application uses an external configuration file.

Keep this file alongside the executable and adjust its settings according to your requirements.

## Compatibility

The application is intended for ABB RobotWare systems using the `EIO.cfg` configuration file format.

Compatibility may vary depending on the RobotWare version and I/O configuration.

It has been tested with RobotWare 5 and 6 EIO.cfg files. RobotWare 7 & 8 compatibility isn't guaranteed.

## Use Cases

- Industrial automation
- ABB robot integration
- PLC engineering
- I/O signal mapping
- Engineering documentation
- System integration
- Reduction of repetitive engineering tasks

## Development

This project was created based on practical requirements from industrial automation and robot integration.

The application was developed using Python, with independently defined requirements, application design and AI-assisted software implementation.

The source code is available in this repository.

## Feedback and Contributions

Feedback, bug reports and suggestions for improvements are welcome.

Please use the Issues section of this repository to report problems or request new features.

## Disclaimer

This is an independent, unofficial project and is not affiliated with, endorsed by or supported by ABB or Siemens.

The software is provided as is, without any warranty. Users are responsible for verifying all generated data before applying it to industrial automation systems.

ABB, RobotWare, Siemens and other mentioned product names are trademarks of their respective owners.
