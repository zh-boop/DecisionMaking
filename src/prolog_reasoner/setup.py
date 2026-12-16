from setuptools import setup

package_name = 'prolog_reasoner'

setup(
    name=package_name,
    version='0.0.0',
    packages=[package_name],
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/prolog',
            ['prolog_reasoner/robot_reasoning.pl']),
    ],
    package_data={
        package_name: ['*.pl'],
    },
    include_package_data=True,
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='lucita',
    maintainer_email='lucita@example.com',
    description='Runtime Prolog reasoning node',
    license='Apache-2.0',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'inference_node = prolog_reasoner.inference_node:main',
        ],
    },
)
